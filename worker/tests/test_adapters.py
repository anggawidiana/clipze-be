from __future__ import annotations

import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace

from clipze_worker.pipeline.adapters import (
    WhisperTranscriber,
    YtDlpDownloader,
    initial_prompt_for_language,
)


class FakeModel:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def transcribe(self, audio: str, **kwargs: object):
        self.calls.append((audio, kwargs))
        word = SimpleNamespace(word=" Halo", start=0.0, end=1.0)
        segment = SimpleNamespace(
            start=0.0,
            end=1.0,
            text=" Halo",
            words=[word],
        )
        info = SimpleNamespace(duration=10.0, language=kwargs.get("language") or "id")
        return iter([segment]), info


def test_initial_prompt_for_language_only_covers_id_and_en() -> None:
    indonesian = initial_prompt_for_language("id")
    english = initial_prompt_for_language("en")

    assert indonesian is not None
    assert "berbahasa Indonesia" in indonesian
    assert "tanda baca" in indonesian
    assert english is not None
    assert "English-language" in english
    assert initial_prompt_for_language(" ID ") == indonesian
    assert initial_prompt_for_language("EN") == english
    assert initial_prompt_for_language(None) is None
    assert initial_prompt_for_language("auto") is None
    assert initial_prompt_for_language("fr") is None


def test_whisper_transcriber_passes_initial_prompt_for_explicit_language(
    settings,
) -> None:
    model = FakeModel()
    transcriber = WhisperTranscriber(settings)
    transcriber._model = model
    fractions: list[float] = []

    transcript = transcriber.transcribe(
        Path("audio.wav"),
        "id",
        10.0,
        threading.Event(),
        fractions.append,
    )

    assert len(model.calls) == 1
    audio, kwargs = model.calls[0]
    assert audio == "audio.wav"
    assert kwargs["language"] == "id"
    assert kwargs["word_timestamps"] is True
    assert kwargs["vad_filter"] is True
    assert kwargs["beam_size"] == 5
    assert kwargs["condition_on_previous_text"] is False
    assert kwargs["initial_prompt"] == initial_prompt_for_language("id")
    assert transcript.language == "id"
    assert transcript.words[0].word == "Halo"
    assert fractions[-1] == 1.0


def test_ytdlp_downloader_fetches_title_and_thumbnail_without_downloading(
    monkeypatch,
) -> None:
    class FakeYoutubeDL:
        def __init__(self, options: dict[str, object]) -> None:
            assert options["skip_download"] is True

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> bool:
            return False

        def extract_info(self, url: str, download: bool = True):
            assert download is False
            return {
                "title": "  Judul\nVideo Asli ",
                "thumbnail": "https://example.com/thumb.jpg",
            }

    monkeypatch.setitem(
        sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=FakeYoutubeDL)
    )

    metadata = YtDlpDownloader().fetch_metadata(
        "https://example.com/video", threading.Event()
    )

    assert metadata is not None
    assert metadata.title == "Judul Video Asli"
    assert metadata.thumbnail_url == "https://example.com/thumb.jpg"


def test_ytdlp_downloader_falls_back_to_thumbnail_list(monkeypatch) -> None:
    class FakeYoutubeDL:
        def __init__(self, options: dict[str, object]) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> bool:
            return False

        def extract_info(self, url: str, download: bool = True):
            return {
                "title": "Video",
                "thumbnails": [
                    {"url": "https://example.com/small.jpg"},
                    {"url": "https://example.com/large.jpg"},
                ],
            }

    monkeypatch.setitem(
        sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=FakeYoutubeDL)
    )

    metadata = YtDlpDownloader().fetch_metadata(
        "https://example.com/video", threading.Event()
    )

    assert metadata is not None
    assert metadata.thumbnail_url == "https://example.com/large.jpg"


def test_ytdlp_downloader_metadata_failure_returns_none(monkeypatch) -> None:
    class FailingYoutubeDL:
        def __init__(self, options: dict[str, object]) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> bool:
            return False

        def extract_info(self, url: str, download: bool = True):
            raise RuntimeError("metadata down")

    monkeypatch.setitem(
        sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=FailingYoutubeDL)
    )

    assert (
        YtDlpDownloader().fetch_metadata(
            "https://example.com/video", threading.Event()
        )
        is None
    )


def test_whisper_transcriber_omits_initial_prompt_for_auto_language(settings) -> None:
    model = FakeModel()
    transcriber = WhisperTranscriber(settings)
    transcriber._model = model

    transcriber.transcribe(
        Path("audio.wav"),
        None,
        10.0,
        threading.Event(),
        lambda fraction: None,
    )

    _, kwargs = model.calls[0]
    assert kwargs["language"] is None
    assert "initial_prompt" not in kwargs
