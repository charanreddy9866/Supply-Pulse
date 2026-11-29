from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All settings can be overridden with SP_* environment variables or a .env file."""

    model_config = SettingsConfigDict(env_prefix="SP_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./supplypulse.db"
    # When unset, an in-process bus is used (single-process dev mode).
    redis_url: str | None = None

    mqtt_enabled: bool = False
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_topic: str = "supplypulse/bins/+/reading"

    # Sensor smoothing: median over `smoothing_window` readings, and a new
    # count must be seen `debounce_readings` times in a row before it is emitted.
    smoothing_window: int = 5
    debounce_readings: int = 3

    forecast_window_days: int = 14
    alert_runout_hours: float = 48.0
    # Forecasts below this confidence (e.g. < ~1 day of history) never raise RUNOUT_SOON.
    min_forecast_confidence: float = 0.3

    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    alert_email_from: str = "alerts@supplypulse.local"
    alert_email_to: str | None = None

    cors_origins: str = "*"
    # Built React app served by the dev app (run `npm run build` in web/ first).
    web_dist: str = "web/dist"

    # Hosted demo: seed on startup and simulate bins + staff activity in-process.
    demo_mode: bool = False
    demo_interval_s: float = 2.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
