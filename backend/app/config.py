from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    jarvis_host: str = "127.0.0.1"
    jarvis_port: int = 8765
    jarvis_data_dir: str = ""
    jarvis_approved_dirs: str = ""
    max_tool_iterations: int = 5
    jarvis_state_reset_seconds: float = 4.0
    max_document_bytes: int = 10_000_000
    max_document_characters: int = 120_000
    groq_transcription_model: str = "whisper-large-v3-turbo"
    voice_max_recording_seconds: int = 60
    voice_max_upload_bytes: int = 10_000_000
    voice_language: str = ""
    voice_tts_voice: str = "en-US-AriaNeural"
    voice_tts_rate: str = "+0%"
    voice_tts_volume: str = "+0%"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
