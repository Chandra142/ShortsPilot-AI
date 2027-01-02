"""Backend configuration for ShortsPilot AI SaaS platform (env-driven, zero secrets hardcoded)."""

from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import List

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _csv_env(name: str, default: List[str]) -> List[str]:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return list(default)
    return [x.strip() for x in raw.split(",") if x.strip()]


def normalize_database_url(url: str) -> str:
    """Ensure Neon/Render postgres:// or postgresql:// URLs use installed psycopg v3 driver."""
    raw = (url or "").strip()
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://"):]
    return raw


class BackendSettings:
    """Typed runtime settings loaded from environment variables."""

    def __init__(self) -> None:
        self.app_name: str = os.getenv("APP_NAME", "ShortsPilot AI")
        self.app_env: str = os.getenv("APP_ENV", "development").lower()
        self.is_production: bool = self.app_env == "production"

        # Database: PostgreSQL in production; local SQLite fallback for tests/local dev
        default_db = f"sqlite:///{(BASE_DIR / 'data' / 'shortspilot_saas.db').as_posix()}"
        self.database_url: str = normalize_database_url(os.getenv("DATABASE_URL", default_db))
        self.legacy_sqlite_path: Path = Path(
            os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "shortspilot.db"))
        )

        # Security secrets (ephemeral dev fallback only; production MUST provide strong values!)
        raw_secret = os.getenv("APP_SECRET_KEY", "").strip()
        raw_enc = os.getenv("CREDENTIALS_ENCRYPTION_KEY", "").strip()
        if self.is_production and (len(raw_secret) < 24 or len(raw_enc) < 24):
            raise RuntimeError(
                "Production mode requires APP_SECRET_KEY and CREDENTIALS_ENCRYPTION_KEY (>= 24 chars)."
            )
        self.app_secret_key: str = raw_secret or secrets.token_urlsafe(32)
        self.encryption_key: str = raw_enc or self.app_secret_key

        # Cookie & CSRF security
        self.session_cookie_name: str = os.getenv("SESSION_COOKIE_NAME", "sp_session")
        self.csrf_cookie_name: str = os.getenv("CSRF_COOKIE_NAME", "sp_csrf")
        self.cookie_secure: bool = _bool_env("COOKIE_SECURE", self.is_production)
        self.cookie_samesite: str = os.getenv("COOKIE_SAMESITE", "lax").lower()
        self.session_ttl_hours: int = max(1, _int_env("SESSION_TTL_HOURS", 168))

        # CORS & Public URLs
        self.public_app_url: str = os.getenv("PUBLIC_APP_URL", "http://127.0.0.1:5173").rstrip("/")
        self.cors_origins: List[str] = _csv_env(
            "CORS_ORIGINS",
            ["http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:8080"],
        )

        # Product flags
        self.public_registration_enabled: bool = _bool_env("PUBLIC_REGISTRATION_ENABLED", False)
        self.demo_mode_enabled: bool = _bool_env("DEMO_MODE_ENABLED", True)
        self.invite_only_mode: bool = _bool_env("INVITE_ONLY_MODE", True)

        # Configurable contact sales details (never invented!)
        self.contact_sales_email: str = os.getenv("CONTACT_SALES_EMAIL", "").strip()
        self.contact_sales_url: str = os.getenv("CONTACT_SALES_URL", "").strip()
        self.company_name: str = os.getenv("COMPANY_NAME", "ShortsPilot AI").strip()

        # Zero-budget & rendering safeguards
        self.allow_paid_api: bool = _bool_env("ALLOW_PAID_API", False)
        self.delete_local_after_publish: bool = _bool_env("DELETE_LOCAL_AFTER_PUBLISH", True)
        self.global_render_concurrency: int = max(1, min(2, _int_env("MAX_CONCURRENT_JOBS", 1)))
        self.ffmpeg_threads: int = max(1, min(4, _int_env("FFMPEG_THREADS", 2)))
        self.default_timezone: str = os.getenv("TIMEZONE", "Asia/Kolkata")
        self.owner_channel_handle: str = os.getenv("OWNER_CHANNEL_HANDLE", "@RedditEmo")

        # Storage paths (portable Linux & Windows pathlib)
        self.media_root: Path = Path(os.getenv("OUTPUT_DIR", str(BASE_DIR / "output"))).resolve()
        self.data_root: Path = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))).resolve()
        self.temp_root: Path = Path(os.getenv("TEMP_DIR", str(BASE_DIR / "temp"))).resolve()
        self.cache_root: Path = Path(os.getenv("CACHE_DIR", str(BASE_DIR / "cache"))).resolve()
        self.backup_root: Path = Path(os.getenv("BACKUP_DIR", str(self.data_root / "backups"))).resolve()

        # Web OAuth 2.0 client (optional until configured in Google Cloud Console)
        self.google_oauth_client_id: str = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
        self.google_oauth_client_secret: str = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
        self.google_oauth_redirect_uri: str = os.getenv(
            "GOOGLE_OAUTH_REDIRECT_URI",
            f"{self.public_app_url}/api/settings/youtube/callback",
        ).strip()

        # Email delivery (optional; skips sending email honestly if unconfigured)
        self.smtp_host: str = os.getenv("SMTP_HOST", "").strip()
        self.smtp_port: int = _int_env("SMTP_PORT", 587)
        self.smtp_user: str = os.getenv("SMTP_USER", "").strip()
        self.smtp_password: str = os.getenv("SMTP_PASSWORD", "").strip()
        self.smtp_from: str = os.getenv("SMTP_FROM", "").strip()

        # Rate limiting
        self.auth_rate_limit_per_min: int = max(5, _int_env("AUTH_RATE_LIMIT_PER_MIN", 20))
        self.api_rate_limit_per_min: int = max(30, _int_env("API_RATE_LIMIT_PER_MIN", 180))

        # Optional free cloud rendering worker via GitHub Actions workflow_dispatch
        self.github_dispatch_token: str = os.getenv("GITHUB_DISPATCH_TOKEN", "").strip()
        self.github_repo: str = os.getenv("GITHUB_REPO", "").strip()  # e.g. "Chandra142/ShortsPilot-AI"
        self.github_worker_workflow: str = os.getenv("GITHUB_WORKER_WORKFLOW", "render-worker.yml").strip()
        self.github_worker_ref: str = os.getenv("GITHUB_WORKER_REF", "main").strip()
        self.cloud_worker_configured: bool = bool(self.github_dispatch_token and self.github_repo)


@lru_cache(maxsize=1)
def get_backend_settings() -> BackendSettings:
    return BackendSettings()
