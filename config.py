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
    SLACK_CHANNEL_LOGS: str = os.getenv("SLACK_CHANNEL_LOGS", "argus-logs")

    # Timezone
    USER_TIMEZONE: str = os.getenv("USER_TIMEZONE", "America/New_York")

    # LLM Settings
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

    # Vector DB (Qdrant)
    QDRANT_HOST: str = os.getenv("QDRANT_HOST", "localhost")
    QDRANT_PORT: int = int(os.getenv("QDRANT_PORT", "6333"))
    QDRANT_COLLECTION: str = os.getenv("QDRANT_COLLECTION", "argus_corpus")
    QDRANT_STORAGE_DIR: Path = BASE_DIR / "data" / "qdrant_storage"

    # Integrations
    APOLLO_API_KEY: str = os.getenv("APOLLO_API_KEY", "")
    CAREER_TRACKER_PATH: Path = BASE_DIR / os.getenv("CAREER_TRACKER_PATH", "data/career_outreach_tracker.xlsx")
    # Academic Docs Path (defaults to Columbia Fall 2026 argus directory)
    _user_columbia = Path("/Users/shakeitabhishek/Documents/columbia/Fall 2026/argus")
    _container_columbia = Path("/documents/columbia/fall 2026/argus")
    if os.getenv("ACADEMIC_DOCS_DIR"):
        ACADEMIC_DOCS_DIR: Path = Path(os.getenv("ACADEMIC_DOCS_DIR"))
    elif _user_columbia.parent.exists():
        ACADEMIC_DOCS_DIR: Path = _user_columbia
    elif _container_columbia.parent.exists():
        ACADEMIC_DOCS_DIR: Path = _container_columbia
    else:
        ACADEMIC_DOCS_DIR: Path = BASE_DIR / "data/academic_docs"

    # CourseWorks Integration (Columbia University LMS)
    COURSEWORKS_BASE_URL: str = os.getenv("COURSEWORKS_BASE_URL", "https://courseworks2.columbia.edu").rstrip("/")
    COURSEWORKS_API_TOKEN: str = os.getenv("COURSEWORKS_API_TOKEN", os.getenv("CANVAS_API_TOKEN", ""))
    COURSEWORKS_SESSION_COOKIE: str = os.getenv("COURSEWORKS_SESSION_COOKIE", os.getenv("CANVAS_SESSION_COOKIE", ""))

    # Google Workspace (Calendar & Gmail)
    GOOGLE_CREDENTIALS_FILE: Path = BASE_DIR / os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")
    GOOGLE_TOKEN_FILE: Path = BASE_DIR / os.getenv("GOOGLE_TOKEN_FILE", "token.json")
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "")
    GOOGLE_REFRESH_TOKEN: str = os.getenv("GOOGLE_REFRESH_TOKEN", "")

    # Browser Automation Sidecar Settings
    BROWSER_WS_ENDPOINT: str = os.getenv("BROWSER_WS_ENDPOINT", "")  # e.g. "ws://argus-browser:3000"
    BROWSER_CDP_ENDPOINT: str = os.getenv("BROWSER_CDP_ENDPOINT", "")  # e.g. "http://argus-browser:9222"
    BROWSER_VNC_URL: str = os.getenv("BROWSER_VNC_URL", "http://localhost:6080/vnc.html")
    BROWSER_SESSIONS_DIR: Path = BASE_DIR / "data" / "browser_sessions"
    BROWSER_DEFAULT_TIMEOUT_MS: int = int(os.getenv("BROWSER_DEFAULT_TIMEOUT_MS", "30000"))
    BROWSER_DEFAULT_HEADLESS: bool = os.getenv("BROWSER_DEFAULT_HEADLESS", "true").lower() == "true"

    @classmethod
    def ensure_directories(cls):
        cls.DATA_DIR.mkdir(parents=True, exist_ok=True)
        cls.ACADEMIC_DOCS_DIR.mkdir(parents=True, exist_ok=True)
        cls.QDRANT_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        cls.BROWSER_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)



config = Config()
config.ensure_directories()
