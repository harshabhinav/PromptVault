import os
import secrets
import sys
from dotenv import load_dotenv

load_dotenv()


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value or not value.strip():
        print(f"[CRITICAL] Configuration Error: {name} environment variable is missing.")
        sys.exit(1)
    return value.strip()


def _resolve_jwt_secret() -> str:
    value = (os.getenv("JWT_SECRET") or "").strip()
    if value:
        return value
    if os.getenv("PROMPTVAULT_ALLOW_EPHEMERAL_JWT") == "1":
        # Dev-only: generate a per-process secret so tokens never persist and
        # no committed fallback is used. All existing sessions are invalidated
        # on every restart.
        return secrets.token_urlsafe(48)
    print("[CRITICAL] JWT_SECRET is not configured. Refusing to boot with an insecure fallback.")
    sys.exit(1)


class Settings:
    DATABASE_URL: str = _require_env("DATABASE_URL")
    PORT: int = int(os.getenv("PORT", "8000"))
    HOST: str = os.getenv("HOST", "127.0.0.1")
    JWT_SECRET: str = _resolve_jwt_secret()
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "10080"))
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587") if os.getenv("SMTP_PORT") else "587")
    SMTP_USERNAME: str = os.getenv("SMTP_USERNAME", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM: str = os.getenv("SMTP_FROM", "")
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:3000")
    EMAIL_VERIFICATION_EXPIRE_MINUTES: int = int(os.getenv("EMAIL_VERIFICATION_EXPIRE_MINUTES", "60"))
    RESEND_VERIFICATION_COOLDOWN_SECONDS: int = int(os.getenv("RESEND_VERIFICATION_COOLDOWN_SECONDS", "60"))
    # Default to development so a laptop with no env override still boots;
    # the Vercel deployment must set ENVIRONMENT=production explicitly (see
    # SECURITY.md §4). Production enforces stricter rules (HSTS, no Swagger,
    # APP_ENCRYPTION_KEY required).
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development").lower()
    ALLOWED_ORIGINS: str = os.getenv("ALLOWED_ORIGINS", "")
    LEGACY_AUTH_ENABLED: bool = os.getenv("LEGACY_AUTH_ENABLED", "false").lower() in ("1", "true", "yes")


settings = Settings()
