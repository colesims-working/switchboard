"""Application configuration with .env loading and Fernet key auto-generation."""

import os

import structlog
from cryptography.fernet import Fernet
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

log = structlog.get_logger()


def _ensure_encryption_key() -> str:
    """Return encryption key from env, or auto-generate one and warn."""
    key = os.environ.get("ENCRYPTION_KEY", "")
    if not key:
        key = Fernet.generate_key().decode()
        os.environ["ENCRYPTION_KEY"] = key
        log.warning("generated_encryption_key", hint="Save this key for production use")
    return key


class Features(BaseSettings):
    """Feature flags — frontend reads GET /api/v1/features."""

    model_config = SettingsConfigDict(env_prefix="FEATURE_")

    enable_spontaneous: bool = True  # v0.1
    enable_auto_mode: bool = False  # v0.2
    enable_council_mode: bool = False  # v0.2
    enable_teams: bool = False  # v0.3


class Settings(BaseSettings):
    """Main application settings, loaded from .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core
    app_name: str = "Switchboard"
    debug: bool = False
    log_level: str = "info"

    # Mode flags
    demo_mode: bool = False
    test_mode: bool = False
    auth_enabled: bool = False

    # Auth (HTTP Basic, for hosted instance)
    auth_user: str = ""
    auth_pass: str = ""

    # Database
    database_url: str = "sqlite+aiosqlite:///data/switchboard.db"

    # Encryption
    encryption_key: str = ""

    # Server
    host: str = "0.0.0.0"
    port: int = 9000

    # CORS
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    # Budget defaults
    default_token_budget: int = 100_000
    default_max_tokens: int = 4096

    # Rate limiting
    rate_limit_rpm: int = 60

    # Features
    features: Features = Features()

    @field_validator("encryption_key", mode="before")
    @classmethod
    def ensure_encryption_key(cls, v: str) -> str:
        if not v:
            return _ensure_encryption_key()
        return v

    def get_fernet(self) -> Fernet:
        return Fernet(self.encryption_key.encode() if isinstance(self.encryption_key, str) else self.encryption_key)


def get_settings() -> Settings:
    """Create and return a Settings instance."""
    return Settings()
