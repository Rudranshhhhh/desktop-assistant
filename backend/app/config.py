from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    jarvis_host: str = "127.0.0.1"
    jarvis_port: int = 8765
    jarvis_approved_dirs: str = ""
    max_tool_iterations: int = 5
    jarvis_state_reset_seconds: float = 4.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
