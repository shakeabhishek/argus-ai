import json
import logging
import re
from typing import Any, Dict, List, Optional
from config import config
from src.memory.learnings_manager import LearningsManager
from src.memory.daily_logger import DailyLogManager
from src.memory.channel_registry import ChannelRegistry

logger = logging.getLogger(__name__)


class AutoLearningEngine:
    """Autonomous learning system that observes user conversations, detects implicit
    behavioral corrections, operational guidelines, and channel topologies, and
    automatically persists them into Swarm Learnings without requiring manual commands."""

    LEARNING_INDICATORS = [
        "always ", "never ", "don't ", "dont ", "stop ", "make sure ",
        "from now on", "ensure that", "remember to", "prefer ", "i prefer",
        "too long", "too verbose", "keep it under", "only use", "should always",
        "should never", "must be", "must not", "this channel is", "in this channel we"
    ]

    def __init__(
        self,
        learnings_manager: Optional[LearningsManager] = None,
        daily_logger: Optional[DailyLogManager] = None,
        channel_registry: Optional[ChannelRegistry] = None,
    ):
        self.learnings = learnings_manager or LearningsManager()
        self.daily_logger = daily_logger or DailyLogManager()
        self.channel_registry = channel_registry or ChannelRegistry()

        # Initialize Gemini client if configured
        self._client = None
        if config.GEMINI_API_KEY:
            try:
                from google import genai
                self._client = genai.Client(api_key=config.GEMINI_API_KEY)
            except Exception as e:
                logger.warning(f"[AutoLearningEngine] Gemini client init failed: {e}")

    def inspect_and_learn(
        self,
        user_message: str,
        user_name: str = "User",
        user_id: str = "default_owner",
        channel: str = "general",
        channel_id: str = "",
    ) -> Dict[str, Any]:
        """Analyzes a user's conversational message.
        If a rule, operational constraint, or channel identity is detected,
        it automatically persists it and returns metadata for Slack feedback."""
        msg_clean = user_message.strip()
        msg_lower = msg_clean.lower()

        # Ignore trivial queries, greetings, or explicit rule commands (handled by direct router)
        if len(msg_clean) < 10 or re.search(r"^(?:add\s+)?(?:rule|learning):", msg_clean, re.IGNORECASE):
            return {"learned": False}

        # Check for explicit channel identity statements (e.g. "this is the ai-radar channel", "this channel is for papers")
        channel_learned = self._check_channel_learning(msg_lower, channel_id)

        # Fast heuristic screening: does this message sound like a directive or correction?
        has_learning_signal = any(indicator in msg_lower for indicator in self.LEARNING_INDICATORS)
        if not has_learning_signal and not channel_learned:
            return {"learned": False}

        # Distill rule using LLM or rule-based fallback
        distilled = self._distill_rule(msg_clean, user_name)

        if not distilled or not distilled.get("is_rule"):
            if channel_learned:
                return {
                    "learned": True,
                    "type": "CHANNEL",
                    "channel": channel_learned,
                    "notice": f"📍 _Argus learned that this channel is *#{channel_learned}*._",
                }
            return {"learned": False}

        rule_text = distilled.get("rule", "").strip()
        category = distilled.get("category", "GLOBAL")

        # De-duplicate: check if identical or very similar rule already exists
        existing_rules = self.learnings.list_rules(active_only=True)
        for r in existing_rules:
            if r["rule"].lower() == rule_text.lower() or rule_text.lower() in r["rule"].lower():
                logger.info(f"⚡️ [AutoLearning] Rule already known: '{rule_text}'")
                return {"learned": False}

        # Persist new autonomous rule
        new_rule = self.learnings.add_rule(rule_text, category=category, author=user_name)
        self.daily_logger.log_event(
            event_type="AUTO_LEARNED_RULE",
            user_id=user_id,
            user_name=user_name,
            channel=channel,
            summary=f"Auto-learned Rule #{new_rule['id']} [{category}]: {rule_text}",
        )

        notice = f"💡 _Argus auto-learned rule #{new_rule['id']} `[{category}]`: {rule_text}_"
        if channel_learned:
            notice = f"📍 _Argus recognized this channel as *#{channel_learned}*._\n" + notice

        logger.info(f"✨ [AutoLearning] Auto-learned rule #{new_rule['id']}: '{rule_text}'")
        return {
            "learned": True,
            "type": "RULE",
            "rule": new_rule,
            "channel": channel_learned,
            "notice": notice,
        }

    def _check_channel_learning(self, msg_lower: str, channel_id: str) -> Optional[str]:
        """Detects if user is explaining what the channel is for and maps the channel ID."""
        if not channel_id:
            return None

        # Check for explicit statements
        target_channel = None
        if "ai radar" in msg_lower or "ai-radar" in msg_lower or "arxiv" in msg_lower or "research paper" in msg_lower:
            if any(w in msg_lower for w in ["this channel", "we are in", "here", "this is"]):
                target_channel = "ai-radar"
        elif "career" in msg_lower or "recruiter" in msg_lower or "outreach" in msg_lower:
            if any(w in msg_lower for w in ["this channel", "we are in", "here", "this is"]):
                target_channel = "career-outreach"
        elif "academic" in msg_lower or "coursework" in msg_lower or "homework" in msg_lower:
            if any(w in msg_lower for w in ["this channel", "we are in", "here", "this is"]):
                target_channel = "academic-copilot"
        elif "calendar" in msg_lower or "meeting" in msg_lower or "inbox" in msg_lower:
            if any(w in msg_lower for w in ["this channel", "we are in", "here", "this is"]):
                target_channel = "calendar-inbox"
        elif "linkedin" in msg_lower:
            if any(w in msg_lower for w in ["this channel", "we are in", "here", "this is"]):
                target_channel = "linkedin-content"

        if target_channel:
            self.channel_registry.register_channel_id(channel_id, target_channel)
            return target_channel
        return None

    def _distill_rule(self, user_text: str, user_name: str) -> Optional[Dict[str, Any]]:
        """Uses Gemini with fast lite fallback to extract a clean operational rule."""
        prompt = f"""You are an autonomous cognitive learning engine for the Argus AI agent swarm.
Analyze this user statement from an engineer:
"{user_text}"

Determine if the user is stating a behavioral correction, guideline, preference, constraint, or rule for the AI swarm.
Return ONLY a valid JSON object matching this schema:
{{
  "is_rule": true or false,
  "category": "GLOBAL" | "CAREER" | "ACADEMIC" | "COMMS" | "AI_RADAR" | "LINKEDIN",
  "rule": "A concise, imperative rule statement in 1 sentence. (e.g. 'Keep cold outreach drafts strictly under 90 words with low-friction CTAs.')"
}}
If the user is merely asking a question or greeting, set is_rule to false."""

        def _verdict(raw: str) -> Optional[Dict[str, Any]]:
            raw = re.sub(r"^```json\s*", "", (raw or "").strip())
            raw = re.sub(r"\s*```$", "", raw)
            return json.loads(raw)

        # A model's answer is final, "not a rule" included: asking the next model only burns quota.
        from src.services import openai_client
        if openai_client.available():
            try:
                data = _verdict(openai_client.generate(prompt, max_tokens=300, json_mode=True, timeout=20))
                return data if data.get("is_rule") and data.get("rule") else None
            except Exception as e:
                logger.debug(f"[AutoLearningEngine] OpenAI failed: {e}")
        if self._client:
            models_to_try = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite"]
            for model_name in models_to_try:
                try:
                    response = self._client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                    )
                    if response and response.text:
                        data = _verdict(response.text)
                        return data if data.get("is_rule") and data.get("rule") else None
                except Exception as e:
                    logger.debug(f"[AutoLearningEngine] Model {model_name} failed: {e}")

        # Rule-based regex fallback distillation
        return self._heuristic_distill(user_text)

    def _heuristic_distill(self, text: str) -> Optional[Dict[str, Any]]:
        """Fallback rule extractor using grammatical cues."""
        text_lower = text.lower()
        cat = "GLOBAL"
        if any(w in text_lower for w in ["outreach", "email", "recruiter", "job", "apollo"]):
            cat = "CAREER"
        elif any(w in text_lower for w in ["coursework", "slide", "homework", "canvas", "class"]):
            cat = "ACADEMIC"
        elif any(w in text_lower for w in ["calendar", "meeting", "schedule", "turnaround"]):
            cat = "COMMS"
        elif any(w in text_lower for w in ["paper", "arxiv", "gpu", "cuda", "triton", "kernel"]):
            cat = "AI_RADAR"
        elif any(w in text_lower for w in ["linkedin", "post"]):
            cat = "LINKEDIN"

        # Check for directive patterns
        patterns = [
            r"(?:please\s+)?(?:always|make sure to|remember to)\s+(.+)",
            r"(?:please\s+)?(?:never|don't|dont|stop)\s+(.+)",
            r"(?:from now on|in the future)[,\s]+(?:please\s+)?(.+)",
        ]
        for p in patterns:
            m = re.search(p, text, re.IGNORECASE)
            if m:
                clean_body = m.group(1).strip().rstrip(".")
                return {
                    "is_rule": True,
                    "category": cat,
                    "rule": clean_body[0].upper() + clean_body[1:],
                }

        return None
