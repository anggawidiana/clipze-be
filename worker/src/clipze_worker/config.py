from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SUPPORTED_WHISPER_COMPUTE_TYPES = {
    "int8",
    "int8_float16",
    "float16",
    "float32",
}


class Settings(BaseSettings):
    """Runtime configuration read from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    worker_host: str = "127.0.0.1"
    worker_port: int = Field(default=8000, ge=1, le=65535)

    data_dir: Path = Path("../data")
    nestjs_url: str = "http://localhost:3000"
    internal_api_token: str = Field(min_length=1)

    whisper_model: str = "small"
    whisper_compute: str = "int8"
    whisper_device: str = "auto"

    llm_backend: str = "ollama"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = Field(min_length=1)
    llm_chunk_chars: int = Field(default=6000, ge=500)
    llm_num_ctx: int = Field(default=8192, ge=512)
    ollama_timeout_seconds: float = Field(default=900.0, gt=0)
    clip_min_score: int = Field(default=7, ge=1, le=10)

    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"

    callback_timeout_seconds: float = Field(default=10.0, gt=0)
    callback_max_retries: int = Field(default=3, ge=0, le=10)
    callback_backoff_seconds: float = Field(default=0.5, ge=0)
    log_level: str = "INFO"

    @field_validator("llm_backend")
    @classmethod
    def _validate_llm_backend(cls, value: str) -> str:
        if value.strip().lower() != "ollama":
            raise ValueError("LLM_BACKEND harus 'ollama' pada MVP.")
        return "ollama"

    @field_validator("whisper_compute")
    @classmethod
    def _validate_whisper_compute(cls, value: str) -> str:
        if value not in SUPPORTED_WHISPER_COMPUTE_TYPES:
            allowed = ", ".join(sorted(SUPPORTED_WHISPER_COMPUTE_TYPES))
            raise ValueError(f"WHISPER_COMPUTE harus salah satu dari: {allowed}.")
        return value

    @property
    def data_dir_resolved(self) -> Path:
        return self.data_dir.expanduser().resolve()

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir_resolved / "jobs"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
