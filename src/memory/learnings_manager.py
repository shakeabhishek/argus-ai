import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from config import config

logger = logging.getLogger(__name__)


class LearningsManager:
    """Manages persistent operational rules, behavioral guidelines, and learnings for Argus.
    
    Synchronizes across:
    - data/learnings.json (machine-readable structured store)
    - LEARNINGS.md (human-readable markdown doc in project root)
    - LLM system prompts across all swarm specialist agents
    """

    DEFAULT_JSON_PATH = config.DATA_DIR / "learnings.json"
    DEFAULT_MD_PATH = config.BASE_DIR / "LEARNINGS.md"

    def __init__(
        self,
        json_path: Optional[Path] = None,
        md_path: Optional[Path] = None,
    ):
        self.json_path = json_path or self.DEFAULT_JSON_PATH
        self.md_path = md_path or self.DEFAULT_MD_PATH
        self.rules: List[Dict[str, Any]] = []
        self._load_rules()

    def _load_rules(self):
        """Loads rules from JSON or seeds foundational operational guidelines."""
        if self.json_path.exists():
            try:
                with open(self.json_path, "r", encoding="utf-8") as f:
                    self.rules = json.load(f)
                logger.info(f"Loaded {len(self.rules)} operational rules from {self.json_path.name}")
                self._sync_to_markdown()
                return
            except Exception as e:
                logger.warning(f"Failed to load rules from {self.json_path}: {e}")

        # Initial seed rules
        self.rules = [
            {
                "id": 1,
                "category": "GLOBAL",
                "rule": "Format all responses using Slack mrkdwn (use single asterisks *bold*, bullet points •, no raw headers # or dividers ***).",
                "author": "Abhishek Pillai",
                "created_at": datetime.now().isoformat(),
                "active": True,
            },
            {
                "id": 2,
                "category": "CAREER",
                "rule": "Cold outreach messages must strictly remain between 75-110 words with high technical density and low-friction CTAs.",
                "author": "Abhishek Pillai",
                "created_at": datetime.now().isoformat(),
                "active": True,
            },
            {
                "id": 3,
                "category": "ACADEMIC",
                "rule": "Ground all coursework answers in Columbia University CourseWorks materials with verbatim slide citations.",
                "author": "Abhishek Pillai",
                "created_at": datetime.now().isoformat(),
                "active": True,
            },
            {
                "id": 4,
                "category": "COMMS",
                "rule": "Flag calendar gaps under 15 minutes as high turnaround risk; filter out marketing newsletters in Gmail triage.",
                "author": "Abhishek Pillai",
                "created_at": datetime.now().isoformat(),
                "active": True,
            },
        ]
        self._save_rules()

    def _save_rules(self):
        """Persists rules to JSON and synchronizes human-readable LEARNINGS.md."""
        try:
            self.json_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.json_path, "w", encoding="utf-8") as f:
                json.dump(self.rules, f, indent=2)
            self._sync_to_markdown()
        except Exception as e:
            logger.error(f"Failed to save operational rules: {e}")

    def _sync_to_markdown(self):
        """Generates a clean, readable LEARNINGS.md document in the project root."""
        try:
            lines = [
                "# Argus Swarm Operational Learnings & Rules 📜",
                "",
                "> This document is automatically maintained by Argus. Whenever you teach Argus a rule or correction in Slack,",
                "> it persists here and is dynamically injected into all agent system prompts.",
                "",
                f"*Last Updated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*",
                "",
                "## Active Swarm Rules",
                "",
                "| ID | Category | Rule / Learning | Author | Added Date |",
                "|---|---|---|---|---|",
            ]
            for r in self.rules:
                if r.get("active", True):
                    dt = r.get("created_at", "")[:10]
                    lines.append(f"| `#{r['id']}` | **{r.get('category', 'GLOBAL')}** | {r['rule']} | {r.get('author', 'Admin')} | {dt} |")

            lines.extend([
                "",
                "---",
                "",
                "## How to Teach Argus New Rules in Slack:",
                "- `@Argus add rule: <your instruction>`",
                "- `@Argus rule: <your instruction>`",
                "- `@Argus learning: <your observation>`",
                "- `@Argus show rules` or `@Argus show learnings`",
                "- `@Argus delete rule #<id>`",
                "",
            ])

            with open(self.md_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except Exception as e:
            logger.debug(f"Failed to write LEARNINGS.md: {e}")

    def add_rule(self, rule_text: str, category: str = "GLOBAL", author: str = "Abhishek") -> Dict[str, Any]:
        """Adds a new operational rule/learning and updates both JSON and LEARNINGS.md."""
        next_id = max([r["id"] for r in self.rules], default=0) + 1
        clean_rule = rule_text.strip().rstrip(".")

        # Auto-detect category if mentioned
        cat_upper = category.upper()
        if "outreach" in clean_rule.lower() or "cold email" in clean_rule.lower() or "job" in clean_rule.lower():
            cat_upper = "CAREER"
        elif "coursework" in clean_rule.lower() or "slide" in clean_rule.lower() or "homework" in clean_rule.lower():
            cat_upper = "ACADEMIC"
        elif "calendar" in clean_rule.lower() or "email" in clean_rule.lower() or "meeting" in clean_rule.lower():
            cat_upper = "COMMS"
        elif "paper" in clean_rule.lower() or "arxiv" in clean_rule.lower():
            cat_upper = "AI_RADAR"

        new_rule = {
            "id": next_id,
            "category": cat_upper,
            "rule": clean_rule,
            "author": author,
            "created_at": datetime.now().isoformat(),
            "active": True,
        }
        self.rules.append(new_rule)
        self._save_rules()
        logger.info(f"📜 [Learnings] Added Rule #{next_id} [{cat_upper}]: '{clean_rule}'")
        return new_rule

    def remove_rule(self, rule_id: int) -> bool:
        """Deactivates a rule by its ID."""
        for r in self.rules:
            if r["id"] == rule_id and r.get("active", True):
                r["active"] = False
                self._save_rules()
                logger.info(f"📜 [Learnings] Deactivated Rule #{rule_id}")
                return True
        return False

    def list_rules(self, active_only: bool = True) -> List[Dict[str, Any]]:
        """Returns all rules."""
        if active_only:
            return [r for r in self.rules if r.get("active", True)]
        return self.rules

    def format_rules_for_system_prompt(self) -> str:
        """Formats active rules as a prompt injection block for LLM inference."""
        active = self.list_rules(active_only=True)
        if not active:
            return ""

        lines = [
            "[CRITICAL OPERATIONAL RULES & LEARNINGS]",
            "You MUST strictly adhere to the following user-defined operational rules:",
        ]
        for r in active:
            lines.append(f"• [{r.get('category', 'GLOBAL')}]: {r['rule']}")
        return "\n".join(lines)

    def format_rules_for_slack(self) -> str:
        """Formats active rules for presentation in Slack."""
        active = self.list_rules(active_only=True)
        if not active:
            return "📜 *Argus Learnings Doc:* No operational rules registered."

        lines = [
            "📜 *Argus Operational Rules & Learnings Doc:*\n",
            "These rules are enforced across all specialist agents in the swarm:\n",
        ]
        for r in active:
            lines.append(f"• *#{r['id']}* `[{r['category']}]`: {r['rule']} _(by {r['author']})_")

        lines.append("\n💡 _To add a rule, say: `@Argus rule: <instruction>`_")
        lines.append("💡 _To delete a rule, say: `@Argus delete rule #<id>`_")
        return "\n".join(lines)
