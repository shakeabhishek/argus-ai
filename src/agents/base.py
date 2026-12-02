import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from config import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Base class for all specialist agents in the swarm."""

    _model_cooldowns: Dict[str, float] = {}

    def __init__(self, name: str, role: str, system_prompt: str):
        self.name = name
        self.role = role
        self.system_prompt = system_prompt
        self._client = None
        self._init_client()

    def _init_client(self):
        """Initializes the Gemini GenAI client with fast single-attempt HTTP options (no hidden 5x SDK backoff)."""
        if config.GEMINI_API_KEY:
            try:
                from google import genai
                from google.genai import types
                self._client = genai.Client(
                    api_key=config.GEMINI_API_KEY,
                    http_options=types.HttpOptions(
                        timeout=18000,
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                )
            except Exception as e:
                logger.warning(f"[{self.name}] Failed to initialize Google GenAI client: {e}")
        else:
            logger.info(f"[{self.name}] GEMINI_API_KEY not configured; running in mock/preview mode.")

    def report_status(self, context: Optional[Dict[str, Any]], step_text: str):
        """Reports a live step-by-step status update to Slack (strictly <= 48 chars per Slack API limit)."""
        if context and callable(context.get("status_callback")) and step_text:
            try:
                clean_step = " ".join(step_text.split())
                if len(clean_step) > 48:
                    clean_step = clean_step[:45].rstrip(".") + "..."
                context["status_callback"](clean_step)
            except Exception:
                pass

    def generate_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        """Calls the LLM with fast single-attempt primary and parallel failover racing."""
        import time
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from src.utils.slack_formatter import SlackFormatter

        slack_formatting_guidelines = (
            "\n\n[SLACK FORMATTING & MINIMALIST TYPOGRAPHY RULES]\n"
            "Format your response so it is lean, minimalist, visually scannable, and never a noisy text dump:\n"
            "1. ZERO Decorative Emojis: Do NOT use emojis (no 📅, 📚, 🎯, 🔥, 💡, ✅, 🚀, ⚠️, etc.). Rely on clean typography, spacing, and structure.\n"
            "2. Restrained Bolding: NEVER bold entire sentences or whole bullets. Only bold short section headers (2–4 words) or short inline labels (*Key Term:* explanation).\n"
            "3. Section Headers: Put short bold headers on their own line (*Core Concept*, *Key Takeaways*) with a blank line before each section.\n"
            "4. Native Tables for Structured Data: Whenever presenting comparisons, schedules, multi-item lists with attributes, or metrics, output a concise Markdown pipe table (`| Column A | Column B | Column C |`) with short cell values—Argus renders this natively as a sleek Slack table widget.\n"
            "5. Mathematical Formulas & Equations:\n"
            "   - For key standalone equations or fractions, write a ```latex\\n...\\n``` block.\n"
            "   - For short inline formulas, wrap them in inline code backticks with clean Unicode math symbols (e.g. `Direct Costs = Actual Rate × Actual Input`).\n"
            "6. Bullet Points & Hierarchy:\n"
            "   - Top-level bullets: `• *Label:* concise explanation` (keep bullets crisp, 1–2 lines max)\n"
            "   - Sub-bullets: indent by 2 spaces (`  ◦ sub-item`)\n"
            "7. Slack Syntax Constraints:\n"
            "   - Bold: *text* (NEVER double asterisks **text**)\n"
            "   - Links: <URL|short label> (NEVER dump raw long URLs)\n"
            "   - Mentions: Do NOT ping or mention the user using @ or <@...>\n"
        )
        user_ctx = (context or {}).get("user_context", "")
        user_block = f"\n\n{user_ctx}\n" if user_ctx else ""
        rules_ctx = (context or {}).get("rules_context", "")
        rules_block = f"\n\n{rules_ctx}\n" if rules_ctx else ""
        thread_ctx = (context or {}).get("thread_context", "")
        thread_block = f"\n\n[RECENT THREAD CONVERSATION]\n{thread_ctx}\n" if thread_ctx else ""
        cross_channel_ctx = (context or {}).get("cross_channel_context", "")
        cross_channel_block = f"\n\n{cross_channel_ctx}\n" if cross_channel_ctx else ""

        # Keep only compact metadata (avoid duplicating thread_context/rules_context/user_context/image_paths)
        meta_ctx = {
            k: v for k, v in (context or {}).items()
            if k in {"user_name", "channel"} and v
        }
        full_prompt = (
            f"System: {self.system_prompt}{slack_formatting_guidelines}"
            f"{rules_block}{user_block}{thread_block}{cross_channel_block}"
            f"\n\nMetadata: {meta_ctx}\n\nUser Request: {user_prompt}"
        )

        if self._client:
            contents = [full_prompt]
            if context and "image_paths" in context:
                try:
                    from PIL import Image
                    for path in context["image_paths"][:2]:
                        try:
                            img = Image.open(path)
                            img.load()  # verify it's readable
                            contents.append(img)
                        except Exception as e:
                            logger.warning(f"Could not load image {path}: {e}")
                except ImportError:
                    logger.warning("PIL not installed, skipping image attachment")

            primary_model = config.GEMINI_MODEL or "gemini-3.8-flash"
            fallback_pool = [
                m for m in [
                    "gemini-3.5-flash-lite",
                    "gemini-flash-lite-latest",
                    "gemini-3.6-flash",
                ]
                if m != primary_model
            ]

            now_ts = time.time()
            t_start = time.time()
            last_err = None
            from src.services.observability import telemetry
            ch_name = str((context or {}).get("channel", ""))
            u_name = str((context or {}).get("user_name", ""))
            cit_count = len((context or {}).get("_grounded_results", []) or [])

            # 1. Try primary model first if not currently on cooldown
            if self._model_cooldowns.get(primary_model, 0) <= now_ts:
                try:
                    if not (context and context.get("_custom_gen_status_sent")):
                        self.report_status(context, f"Synthesizing with {primary_model}...")
                    response = self._client.models.generate_content(
                        model=primary_model,
                        contents=contents,
                    )
                    if response and response.text:
                        tid = telemetry.record_generation(
                            agent=self.name,
                            model=primary_model,
                            latency_ms=(time.time() - t_start) * 1000.0,
                            prompt_preview=user_prompt,
                            response_preview=response.text,
                            status="ok",
                            fallback_used=False,
                            channel=ch_name,
                            user_name=u_name,
                            citations_count=cit_count,
                        )
                        if context is not None:
                            context["_last_trace_id"] = tid
                        return SlackFormatter.format_for_slack(response.text)
                except Exception as e:
                    last_err = e
                    err_str = str(e)
                    logger.warning(f"[{self.name}] Primary model '{primary_model}' failed: {e}")
                    if any(code in err_str for code in ["503", "UNAVAILABLE", "429", "DEADLINE_EXCEEDED"]):
                        self._model_cooldowns[primary_model] = time.time() + 90.0

            # 2. Race independent fallback models in parallel (text-only) so first 200 OK wins immediately
            self.report_status(context, "Racing backup Gemini models...")

            def _call_fallback(model_name: str):
                resp = self._client.models.generate_content(
                    model=model_name,
                    contents=[full_prompt],
                )
                if resp and resp.text:
                    return model_name, resp.text
                raise RuntimeError(f"Empty response from {model_name}")

            executor = ThreadPoolExecutor(max_workers=len(fallback_pool))
            future_to_model = {executor.submit(_call_fallback, m): m for m in fallback_pool}
            try:
                for fut in as_completed(future_to_model, timeout=20):
                    mname = future_to_model[fut]
                    try:
                        winner_model, winner_text = fut.result()
                        logger.info(f"[{self.name}] Parallel failover succeeded via '{winner_model}'")
                        tid = telemetry.record_generation(
                            agent=self.name,
                            model=winner_model,
                            latency_ms=(time.time() - t_start) * 1000.0,
                            prompt_preview=user_prompt,
                            response_preview=winner_text,
                            status="ok",
                            fallback_used=True,
                            channel=ch_name,
                            user_name=u_name,
                            citations_count=cit_count,
                        )
                        if context is not None:
                            context["_last_trace_id"] = tid
                        executor.shutdown(wait=False, cancel_futures=True)
                        return SlackFormatter.format_for_slack(winner_text)
                    except Exception as fe:
                        last_err = fe
                        logger.warning(f"[{self.name}] Fallback model '{mname}' failed: {fe}")
            except Exception as timeout_err:
                last_err = timeout_err
                logger.warning(f"[{self.name}] Parallel failover race timed out: {timeout_err}")
            finally:
                executor.shutdown(wait=False, cancel_futures=True)

            logger.error(f"[{self.name}] All Gemini models failed. Falling back to deterministic response: {last_err}")
            tid = telemetry.record_generation(
                agent=self.name,
                model=primary_model,
                latency_ms=(time.time() - t_start) * 1000.0,
                prompt_preview=user_prompt,
                response_preview="[deterministic_fallback]",
                status="error",
                fallback_used=True,
                channel=ch_name,
                user_name=u_name,
                citations_count=cit_count,
                error=str(last_err),
            )
            if context is not None:
                context["_last_trace_id"] = tid
            return SlackFormatter.format_for_slack(self.fallback_response(user_prompt, context))

        return SlackFormatter.format_for_slack(self.fallback_response(user_prompt, context))

    def plan_tool_call(
        self,
        user_prompt: str,
        tools_catalog: str,
        context: Optional[Dict[str, Any]] = None,
        extra_instructions: str = "",
    ) -> Optional[Dict[str, Any]]:
        """LLM-first structured JSON tool & parameter planner (no brittle keyword shortcuts).

        Uses fast Gemini Flash-Lite / primary models with cooldown-aware parallel failover to
        reason about user intent, relative dates, and tool parameters. Returns:
            {"tool": "<name>", "args": {...}, "reasoning": "..."}
        or None if the LLM API is unavailable.
        """
        if not self._client or not user_prompt:
            return None

        import json
        import re
        import time
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from datetime import datetime
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(getattr(config, "USER_TIMEZONE", "America/New_York"))
        now_local = datetime.now(tz)
        now_str = now_local.strftime("%A, %Y-%m-%d %I:%M %p %Z")
        ch = (context or {}).get("channel", "")
        thread_ctx = ((context or {}).get("thread_context") or "")[-1200:]
        has_files = bool((context or {}).get("image_paths") or (context or {}).get("attached_file_context"))

        planner_prompt = (
            f"You are the intelligent Tool Router for {self.name} ({self.role}).\n"
            f"Current Local Time: {now_str} (Timezone: {tz.key})\n"
            f"Current Slack Channel: #{ch or 'dm'}\n"
            f"Has Attached Image/File: {has_files}\n"
        )
        if thread_ctx:
            planner_prompt += f"\nRecent Thread Context:\n{thread_ctx}\n"
        if extra_instructions:
            planner_prompt += f"\nRouting Guidance:\n{extra_instructions}\n"

        planner_prompt += (
            f"\nAvailable Tools:\n{tools_catalog}\n\n"
            f"User Message: \"{user_prompt}\"\n\n"
            f"Think carefully about what the user actually wants (resolve any relative dates like 'tomorrow', "
            f"'this Friday', 'next week', 'day after tomorrow' into exact YYYY-MM-DD dates using Current Local Time above).\n"
            f"Return STRICTLY valid JSON (no markdown fences, no commentary):\n"
            f'{{"tool": "<exact_tool_name>", "args": {{}}, "reasoning": "<short 1-sentence reason>"}}'
        )

        # Prefer low-latency Flash-Lite models for routing so tool selection takes ~0.5-1.5s
        now_ts = time.time()
        candidate_models = [
            m for m in [
                "gemini-flash-lite-latest",
                "gemini-3.5-flash-lite",
                config.GEMINI_MODEL or "gemini-3.8-flash",
                "gemini-3.6-flash",
            ]
            if self._model_cooldowns.get(m, 0) <= now_ts
        ] or ["gemini-flash-lite-latest", "gemini-3.5-flash-lite"]

        def _parse_json(raw: str) -> Optional[Dict[str, Any]]:
            txt = (raw or "").strip()
            txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()
            m = re.search(r"\{[\s\S]*\}", txt)
            if not m:
                return None
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and obj.get("tool"):
                if not isinstance(obj.get("args"), dict):
                    obj["args"] = {}
                return obj
            return None

        def _call_one(model_name: str) -> Dict[str, Any]:
            from google.genai import types
            resp = self._client.models.generate_content(
                model=model_name,
                contents=[planner_prompt],
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                ),
            )
            parsed = _parse_json(resp.text if resp else "")
            if parsed:
                return parsed
            raise ValueError(f"Unparseable planner JSON from {model_name}")

        # Race top 2 fast models in parallel for sub-second routing
        race_models = candidate_models[:2]
        executor = ThreadPoolExecutor(max_workers=len(race_models))
        fut_map = {executor.submit(_call_one, m): m for m in race_models}
        try:
            for fut in as_completed(fut_map, timeout=10):
                mname = fut_map[fut]
                try:
                    result = fut.result()
                    logger.info(f"[{self.name}] LLM Router ({mname}) -> tool={result.get('tool')} args={result.get('args')}")
                    executor.shutdown(wait=False, cancel_futures=True)
                    return result
                except Exception as e:
                    err_s = str(e)
                    if any(code in err_s for code in ["503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED"]):
                        self._model_cooldowns[mname] = time.time() + 90.0
                    logger.debug(f"[{self.name}] Planner model '{mname}' failed: {e}")
        except Exception as te:
            logger.debug(f"[{self.name}] Planner race timed out: {te}")
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

        return None

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str = "audio/mp4") -> str:
        """Transcribes a Slack voice clip or audio attachment using Gemini multimodal audio."""
        if not self._client or not audio_bytes:
            return ""
        try:
            from google.genai import types
            part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)
            for model_name in [config.GEMINI_MODEL or "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]:
                try:
                    resp = self._client.models.generate_content(
                        model=model_name,
                        contents=["Transcribe this voice note accurately and concisely. Output only the spoken text.", part],
                    )
                    if resp and resp.text:
                        return resp.text.strip()
                except Exception as e:
                    logger.warning(f"[{self.name}] Audio transcription failed on {model_name}: {e}")
        except Exception as e:
            logger.warning(f"[{self.name}] Audio transcription setup error: {e}")
        return ""

    @abstractmethod
    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        """Deterministic response returned when API key is not yet set up."""
        pass

    @abstractmethod
    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Main execution entrypoint for this specialist."""
        pass
