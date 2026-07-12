"""Application configuration powered by ``pydantic-settings``."""

from pydantic_settings import (  # type: ignore[import-not-found]  # Third-party package lacks type hints.
    BaseSettings,
    SettingsConfigDict,
)


class Settings(BaseSettings):
    """Centralised application settings with environment variable support."""

    # General
    env: str = "local"  # local|dev|prod
    log_level: str = "INFO"

    # Backup job
    backup_source: str | None = None
    backup_dest: str | None = None
    backup_include_hidden: bool = False

    # Scraper
    user_agent: str = "python-automation-template/0.1"
    request_timeout_s: float = 20.0

    model_config = SettingsConfigDict(env_file=".env", env_prefix="APP_", extra="ignore")


settings = Settings()
