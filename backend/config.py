import os
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

# Resolve configuration from the project root, not the terminal's current folder.
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _database_uri() -> str:
    configured = (os.getenv("DATABASE_URL") or "").strip()
    if not configured:
        return f"sqlite:///{(BACKEND_DIR / 'logfob.db').as_posix()}"

    # Resolve relative SQLite paths from the project root so the importer and
    # Flask app share the same file even when started from different folders.
    if configured.startswith("sqlite:///") and configured != "sqlite:///:memory:":
        raw_path = configured[len("sqlite:///"):]
        path = Path(raw_path)
        if not path.is_absolute():
            path = (PROJECT_ROOT / path).resolve()
            return f"sqlite:///{path.as_posix()}"

    # requirements.txt installs psycopg (v3). Hosts such as Vercel/Neon/Supabase hand out
    # plain postgres:// or postgresql:// URLs, which SQLAlchemy maps to the (not installed)
    # psycopg2 driver and crashes at import time. Select the installed driver explicitly.
    for prefix in ("postgres://", "postgresql://"):
        if configured.startswith(prefix):
            return "postgresql+psycopg://" + configured[len(prefix):]
    return configured


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "local-development-only-change-before-deployment")
    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 15 * 1024 * 1024
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if origin.strip()
    ]
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    JSON_SORT_KEYS = False
