from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="VT_", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+asyncpg://voicetwin:voicetwin@localhost:5432/voicetwin"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: SecretStr = Field(..., min_length=32)
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    # 32-byte base64 key that wraps per-user data keys (envelope encryption)
    master_key: SecretStr = Field(..., min_length=40)
    storage_dir: str = "./data/storage"
    cors_origins: list[str] = ["http://localhost:3000"]
    # TTS engine workers (separate processes); token is shared secret between api and workers
    tts_workers: dict[str, str] = {"chatterbox-turbo": "http://localhost:8101",
                                   "qwen3-tts": "http://localhost:8102"}
    worker_token: SecretStr = SecretStr("")
    default_tts_engine: str = "qwen3-tts"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
