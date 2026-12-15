from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="VT_", extra="ignore",
                                      populate_by_name=True)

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
    tts_workers: dict[str, str] = {"zipvoice": "http://localhost:8103"}
    worker_token: SecretStr = SecretStr("")
    default_tts_engine: str = "zipvoice"  # runs on any CPU (docs/tts-selection.md)
    # provider keys are read without the VT_ prefix so the usual names work
    groq_api_key: SecretStr = Field(SecretStr(""), validation_alias="GROQ_API_KEY")
    deepgram_api_key: SecretStr = Field(SecretStr(""), validation_alias="DEEPGRAM_API_KEY")
    # any OpenAI-compatible server on this machine: the bundled llama.cpp, or Ollama's /v1
    local_llm_url: str = "http://localhost:8080/v1"
    local_llm_model: str = "qwen2.5-1.5b-instruct"
    # "local", or e.g. "groq:openai/gpt-oss-20b" to opt in to the cloud
    llm_simple: str = "local"
    llm_complex: str = "local"
    llm_fallbacks: list[str] = ["local"]
    llm_timeout_s: float = 20
    local_llm_timeout_s: float = 180  # a long prompt takes a while to read on a CPU
    llm_requests_per_min: int = 30
    semantic_cache_threshold: float = 0.93
    stt_order: list[str] = ["local"]  # add "groq" to opt in; first available wins, next is fallback
    local_whisper_model: str = "small"  # "base" mishears too many verification words
    # prices (USD) verified 2026-12-10 on console.groq.com/docs/models; editable per deployment
    prices: dict[str, dict[str, float]] = {
        "groq:whisper-large-v3-turbo": {"per_audio_hour": 0.04},
        "groq:whisper-large-v3": {"per_audio_hour": 0.111},
        "groq:openai/gpt-oss-20b": {"in_per_m": 0.17, "out_per_m": 0.36},
        "groq:openai/gpt-oss-120b": {"in_per_m": 0.33, "out_per_m": 0.71},
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
