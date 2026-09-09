import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("'\""))




class Config:
    # Base Directories
    BASE_DIR: Path = BASE_DIR
    DATA_DIR: Path = BASE_DIR / "data"

    # Slack Settings
    SLACK_BOT_TOKEN: str = os.getenv("SLACK_BOT_TOKEN", "")
    SLACK_APP_TOKEN: str = os.getenv("SLACK_APP_TOKEN", "")
    SLACK_SIGNING_SECRET: str = os.getenv("SLACK_SIGNING_SECRET", "")

    # Channels
    SLACK_CHANNEL_AI_RADAR: str = os.getenv("SLACK_CHANNEL_AI_RADAR", "ai-radar")
    SLACK_CHANNEL_CAREER: str = os.getenv("SLACK_CHANNEL_CAREER", "career-outreach")
    SLACK_CHANNEL_ACADEMIC: str = os.getenv("SLACK_CHANNEL_ACADEMIC", "academic-copilot")
    SLACK_CHANNEL_CALENDAR: str = os.getenv("SLACK_CHANNEL_CALENDAR", "calendar-inbox")
    SLACK_CHANNEL_LINKEDIN: str = os.getenv("SLACK_CHANNEL_LINKEDIN", "linkedin-content")

    # LLM Settings
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    # Vector DB (Qdrant)
    QDRANT_HOST: str = os.getenv("QDRANT_HOST", "localhost")
    QDRANT_PORT: int = int(os.getenv("QDRANT_PORT", "6333"))
    QDRANT_COLLECTION: str = os.getenv("QDRANT_COLLECTION", "argus_corpus")
    QDRANT_STORAGE_DIR: Path = BASE_DIR / "data" / "qdrant_storage"

    # Integrations
    APOLLO_API_KEY: str = os.getenv("APOLLO_API_KEY", "")
    CAREER_TRACKER_PATH: Path = BASE_DIR / os.getenv("CAREER_TRACKER_PATH", "data/career_outreach_tracker.xlsx")
    ACADEMIC_DOCS_DIR: Path = BASE_DIR / os.getenv("ACADEMIC_DOCS_DIR", "data/academic_docs")

    @classmethod
    def ensure_directories(cls):
        cls.DATA_DIR.mkdir(parents=True, exist_ok=True)
        cls.ACADEMIC_DOCS_DIR.mkdir(parents=True, exist_ok=True)
        cls.QDRANT_STORAGE_DIR.mkdir(parents=True, exist_ok=True)



config = Config()
config.ensure_directories()
