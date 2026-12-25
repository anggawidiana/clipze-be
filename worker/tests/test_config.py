from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from clipze_worker.config import Settings


def build_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "internal_api_token": "token",
        "cloudflare_account_id": "account",
        "cloudflare_api_token": "cloudflare-token",
        "cloudflare_model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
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
    assert settings.cloudflare_model == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert settings.llm_chunk_chars == 6000
    assert settings.llm_timeout_seconds == 120
    assert settings.clip_min_score == 7
    assert settings.callback_max_retries == 3
    assert settings.reframe_sample_fps == 2.0
    assert settings.reframe_face_model_path is None


def test_internal_token_and_cloudflare_settings_are_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("INTERNAL_API_TOKEN", raising=False)
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.delenv("CLOUDFLARE_MODEL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "field",
    ["cloudflare_account_id", "cloudflare_api_token", "cloudflare_model"],
)
def test_cloudflare_fields_must_not_be_empty(field: str) -> None:
    with pytest.raises(ValidationError):
        build_settings(**{field: ""})


def test_cloudflare_api_token_is_masked() -> None:
    settings = build_settings()

    assert settings.cloudflare_api_token.get_secret_value() == "cloudflare-token"
    assert "cloudflare-token" not in repr(settings)


def test_whisper_compute_must_be_supported() -> None:
    with pytest.raises(ValidationError):
        build_settings(whisper_compute="int4")


def test_clip_score_must_stay_in_range() -> None:
    with pytest.raises(ValidationError):
        build_settings(clip_min_score=11)


@pytest.mark.parametrize("value", [0, -1, 10.5])
def test_reframe_sample_fps_must_be_within_range(value: float) -> None:
    with pytest.raises(ValidationError):
        build_settings(reframe_sample_fps=value)


def test_reframe_face_model_path_accepts_override(tmp_path: Path) -> None:
    model = tmp_path / "model.onnx"
    settings = build_settings(reframe_face_model_path=model)

    assert settings.reframe_face_model_path == model


def test_jobs_dir_is_resolved_from_data_dir(tmp_path: Path) -> None:
    settings = build_settings(data_dir=tmp_path / "data")

    assert settings.data_dir_resolved == (tmp_path / "data").resolve()
    assert settings.jobs_dir == (tmp_path / "data").resolve() / "jobs"
