import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from config import config
from src.memory.vector_store import ArgusVectorStore

logger = logging.getLogger(__name__)


class UserMemoryStore:
    """Manages person-specific profiles, facts, and semantic conversation memory."""

    DEFAULT_PROFILES_PATH = config.DATA_DIR / "user_profiles.json"

    def __init__(
        self,
        profiles_path: Optional[Path] = None,
        vector_store: Optional[ArgusVectorStore] = None,
    ):
        self.profiles_path = profiles_path or self.DEFAULT_PROFILES_PATH
        self.vector_store = vector_store or ArgusVectorStore()
        self.profiles: Dict[str, Dict[str, Any]] = {}
        self._load_profiles()

    def _load_profiles(self):
        """Loads user profiles from JSON file or initializes defaults."""
        if self.profiles_path.exists():
            try:
                with open(self.profiles_path, "r", encoding="utf-8") as f:
                    self.profiles = json.load(f)
                logger.info(f"Loaded {len(self.profiles)} user profile(s) from {self.profiles_path.name}")
                return
            except Exception as e:
                logger.warning(f"Failed to load user profiles from {self.profiles_path}: {e}")

        # Initialize with default seed profile for the workspace owner
        self.profiles = {
            "default_owner": {
                "user_id": "default_owner",
                "name": "Abhishek Pillai",
                "role": "Lead AI Systems Engineer & Swarm Creator",
                "facts": [
                    "Graduate student at Columbia University taking COMS 6998 (High Performance ML) and COMS 4118 (OS)",
                    "Specializes in CUDA kernel programming, Triton, distributed inference, and LLM runtimes",
                    "Primary administrator and creator of Argus Swarm",
                ],
                "preferences": {
                    "concise_technical_answers": True,
                    "target_companies": ["Scale AI", "Modal", "Together AI", "CoreWeave", "NVIDIA"],
                },
                "created_at": datetime.now().isoformat(),
                "last_seen": datetime.now().isoformat(),
                "interaction_count": 0,
            }
        }
        self._save_profiles()

    def _save_profiles(self):
        """Persists user profiles to disk."""
        try:
            self.profiles_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.profiles_path, "w", encoding="utf-8") as f:
                json.dump(self.profiles, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save user profiles: {e}")

    def get_or_create_user(
        self,
        user_id: str,
        name: Optional[str] = None,
        username: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Retrieves or creates a profile for a given Slack user ID."""
        if not user_id:
            user_id = "default_owner"

        if user_id not in self.profiles:
            # Check if this is the primary owner
            is_owner = "abhishek" in (name or "").lower() or "abhishek" in (username or "").lower()
            display_name = name or username or f"User_{user_id[-5:]}"

            self.profiles[user_id] = {
                "user_id": user_id,
                "name": display_name,
                "username": username or user_id,
                "role": "Workspace Admin" if is_owner else "Workspace Collaborator / Tester",
                "facts": (
                    [
                        "Graduate student at Columbia University taking COMS 6998 and COMS 4118",
                        "Specializes in GPU kernels (CUDA/Triton) and low-latency LLM serving runtimes",
                        "Primary administrator and creator of Argus Swarm",
                    ]
                    if is_owner
                    else []
                ),
                "preferences": {},
                "created_at": datetime.now().isoformat(),
                "last_seen": datetime.now().isoformat(),
                "interaction_count": 1,
            }
            logger.info(f"✨ Created new person profile for: {display_name} (ID: {user_id})")
        else:
            profile = self.profiles[user_id]
            profile["last_seen"] = datetime.now().isoformat()
            profile["interaction_count"] = profile.get("interaction_count", 0) + 1
            if name and name != profile.get("name") and not profile.get("name", "").startswith("User_"):
                profile["name"] = name
            elif name and profile.get("name", "").startswith("User_"):
                profile["name"] = name

        self._save_profiles()
        return self.profiles[user_id]

    def add_fact(self, user_id: str, fact: str) -> bool:
        """Adds a remembered fact to a user's profile."""
        if user_id not in self.profiles:
            self.get_or_create_user(user_id)

        clean_fact = fact.strip().rstrip(".")
        if clean_fact and clean_fact not in self.profiles[user_id]["facts"]:
            self.profiles[user_id]["facts"].append(clean_fact)
            self._save_profiles()
            logger.info(f"🧠 [Memory] Learned new fact about {self.profiles[user_id]['name']}: '{clean_fact}'")
            return True
        return False

    def extract_facts_from_message(self, user_id: str, message: str):
        """Extracts facts about the user from their conversational inputs."""
        msg = message.strip()

        # 1. Explicit remember command: "remember that I..."
        rem_match = re.search(r"(?:remember\s+(?:that\s+)?)(.+)$", msg, re.IGNORECASE)
        if rem_match:
            self.add_fact(user_id, rem_match.group(1).strip())
            return

        # 2. Name introduction: "My name is X" / "Call me X"
        name_match = re.search(r"(?:my name is|call me|i am|i'm)\s+([A-Z][a-zA-Z\s]{1,30})", msg)
        if name_match:
            detected_name = name_match.group(1).strip()
            # Avoid matching phrases like "I am testing"
            if not any(w in detected_name.lower() for w in ["testing", "asking", "wondering", "curious", "looking"]):
                if user_id in self.profiles and self.profiles[user_id].get("name", "").startswith("User_"):
                    self.profiles[user_id]["name"] = detected_name
                    self._save_profiles()

        # 3. Work/Research declarations: "I work at X", "I study X", "I'm working on X"
        work_match = re.search(r"(?:i work (?:at|on)|i study|i'm working on|i focus on)\s+([^.!?\n]{3,80})", msg, re.IGNORECASE)
        if work_match:
            self.add_fact(user_id, f"Works/studies: {work_match.group(0).strip()}")

    def record_interaction(
        self,
        user_id: str,
        query: str,
        response: str,
        channel: str = "general",
    ):
        """Records an interaction, extracts facts, and indexes into Qdrant semantic memory."""
        if not user_id:
            user_id = "default_owner"

        # Update profile and extract personal facts
        self.get_or_create_user(user_id)
        self.extract_facts_from_message(user_id, query)

        # Index into Qdrant tagged with user_id
        timestamp_sec = int(datetime.now().timestamp())
        doc_id = f"user_mem_{user_id}_{timestamp_sec}"
        turn_text = f"User ({user_id}): {query}\nArgus: {response}"

        try:
            self.vector_store.index_document(
                doc_id=doc_id,
                title=f"User Interaction: {query[:40]}",
                text=turn_text,
                domain="chat_memory",
                metadata={
                    "user_id": user_id,
                    "channel": channel,
                    "timestamp": datetime.now().isoformat(),
                },
            )
            logger.info(f"🧠 [Memory] Indexed conversation turn for User '{user_id}' into Qdrant.")
        except Exception as e:
            logger.warning(f"Could not index interaction to Qdrant: {e}")

    def get_user_context(self, user_id: str, query: str = "") -> str:
        """Constructs a rich personalized context block for the LLM prompt."""
        if not user_id:
            user_id = "default_owner"

        profile = self.profiles.get(user_id)
        if not profile:
            profile = self.get_or_create_user(user_id)

        name = profile.get("name", "User")
        role = profile.get("role", "Collaborator")
        facts = profile.get("facts", [])
        interaction_count = profile.get("interaction_count", 1)

        lines = [
            f"[PERSON-SPECIFIC CONTEXT FOR: {name} (User ID: {user_id})]",
            f"• Role: {role}",
            f"• Total Interactions: {interaction_count}",
        ]

        if facts:
            lines.append("• Known Facts & Preferences about this user:")
            for f in facts[:5]:
                lines.append(f"  - {f}")

        # Retrieve semantically relevant previous turns for this specific user
        if query:
            try:
                past_turns = self.vector_store.search(
                    query=query,
                    domain="chat_memory",
                    user_id=user_id,
                    limit=2,
                )
                if past_turns:
                    lines.append("• Relevant Past Conversation Turns with this user:")
                    for pt in past_turns:
                        snippet = pt.get("payload", {}).get("text", "")
                        if snippet:
                            lines.append(f"  > {snippet.replace(chr(10), ' ')[:160]}...")
            except Exception as e:
                logger.debug(f"Error querying semantic user memory: {e}")

        return "\n".join(lines)

    def clear_user_memory(self, user_id: str) -> bool:
        """Clears remembered facts for a specific user."""
        if user_id in self.profiles:
            self.profiles[user_id]["facts"] = []
            self._save_profiles()
            return True
        return False
