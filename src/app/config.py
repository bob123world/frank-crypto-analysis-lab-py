"""Application configuration powered by ``pydantic-settings``."""

from pathlib import Path

from pydantic_settings import (  # type: ignore[import-not-found]  # Third-party package lacks type hints.
    BaseSettings,
    SettingsConfigDict,
)


class Settings(BaseSettings):
    """Centralised application settings with environment variable support."""

    # General
    env: str = "local"  # local|dev|prod
    log_level: str = "INFO"

    # Storage
    data_dir: Path = Path("data")
    reports_dir: Path = Path("reports")

    # Kraken API (public endpoints only — no credentials needed)
    kraken_api_url: str = "https://api.kraken.com"
    user_agent: str = "frank-crypto-analysis-lab/0.1"
    request_timeout_s: float = 20.0
    api_sleep_s: float = 1.1  # pause between paginated public calls (rate limit ~1/s)

    # Market defaults
    default_pair: str = "XBTUSD"
    default_interval: int = 60  # candle size in minutes

    # Simulation defaults
    initial_cash: float = 10_000.0
    fee_rate: float = 0.0025  # Kraken spot taker fee (0.25 %)
    slippage_bps: float = 5.0  # extra cost per fill, in basis points

    # Reports: "cdn" keeps files small, "inline" embeds plotly.js (~3 MB) for offline use
    report_plotlyjs: str = "cdn"
    report_open_browser: bool = True  # set false on headless machines

    model_config = SettingsConfigDict(env_file=".env", env_prefix="APP_", extra="ignore")


settings = Settings()
