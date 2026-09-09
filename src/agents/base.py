import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from config import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Base class for all specialist agents in the swarm."""

    def __init__(self, name: str, role: str, system_prompt: str):
        self.name = name
        self.role = role
        self.system_prompt = system_prompt
        self._client = None
        self._init_client()

    def _init_client(self):
        """Initializes the Gemini GenAI client if API key is configured."""
        if config.GEMINI_API_KEY:
            try:
                from google import genai
                self._client = genai.Client(api_key=config.GEMINI_API_KEY)
            except Exception as e:
                logger.warning(f"[{self.name}] Failed to initialize Google GenAI client: {e}")
        else:
            logger.info(f"[{self.name}] GEMINI_API_KEY not configured; running in mock/preview mode.")

    def generate_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        """Calls the LLM or returns an intelligent fallback response."""
        full_prompt = f"System: {self.system_prompt}\n\nContext: {context or {}}\n\nUser Request: {user_prompt}"

        if self._client:
            try:
                response = self._client.models.generate_content(
                    model=config.GEMINI_MODEL,
                    contents=full_prompt,
                )
                return response.text or ""
            except Exception as e:
                logger.error(f"[{self.name}] LLM generation error: {e}")
                return f"⚠️ [{self.name}] Encountered error calling model: {e}"

        return self.fallback_response(user_prompt, context)

    @abstractmethod
    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        """Deterministic response returned when API key is not yet set up."""
        pass

    @abstractmethod
    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Main execution entrypoint for this specialist."""
        pass
