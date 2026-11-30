from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from clipze_worker.config import Settings


def build_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "internal_api_token": "token",
        "ollama_model": "llama3.1:8b",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_defaults_match_the_documented_contract() -> None:
    settings = build_settings()

    assert settings.worker_host == "127.0.0.1"
    assert settings.worker_port == 8000
    assert settings.data_dir == Path("../data")
    assert settings.nestjs_url == "http://localhost:3000"
    assert settings.whisper_model == "small"
    assert settings.whisper_compute == "int8"
    assert settings.whisper_device == "auto"
    assert settings.llm_backend == "ollama"
    assert settings.ollama_url == "http://localhost:11434"
    assert settings.llm_chunk_chars == 6000
    assert settings.llm_num_ctx == 8192
    assert settings.ollama_timeout_seconds == 300
    assert settings.clip_min_score == 7
    assert settings.callback_max_retries == 3


def test_internal_token_and_ollama_model_are_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("INTERNAL_API_TOKEN", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_only_ollama_is_accepted() -> None:
    with pytest.raises(ValidationError):
        build_settings(llm_backend="openai")


def test_whisper_compute_must_be_supported() -> None:
    with pytest.raises(ValidationError):
        build_settings(whisper_compute="int4")


def test_clip_score_must_stay_in_range() -> None:
    with pytest.raises(ValidationError):
        build_settings(clip_min_score=11)


def test_jobs_dir_is_resolved_from_data_dir(tmp_path: Path) -> None:
    settings = build_settings(data_dir=tmp_path / "data")

    assert settings.data_dir_resolved == (tmp_path / "data").resolve()
    assert settings.jobs_dir == (tmp_path / "data").resolve() / "jobs"
