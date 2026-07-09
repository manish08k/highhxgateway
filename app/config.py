from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration. All values overridable via environment / .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME: str = "API Gateway SaaS"
    ENV: str = "development"

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./gateway.db"

    # Redis (rate limiting + key cache)
    REDIS_URL: str = "redis://localhost:6379/0"

    # Kafka (usage event streaming for billing)
    KAFKA_BOOTSTRAP_SERVERS: str = "localhost:9092"
    KAFKA_USAGE_TOPIC: str = "gateway.usage.events"
    KAFKA_ENABLED: bool = True

    # Proxy behaviour
    PROXY_TIMEOUT_SECONDS: float = 15.0
    MAX_REQUEST_BODY_BYTES: int = 5 * 1024 * 1024  # 5 MB

    # Security
    API_KEY_PREFIX: str = "agw_"
    ADMIN_JWT_SECRET: str = "change-me-in-production"
    ADMIN_JWT_EXPIRE_MINUTES: int = 60 * 12


@lru_cache
def get_settings() -> Settings:
    return Settings()
