from __future__ import annotations

import threading
from pathlib import Path

from clipze_worker.models import JobPayload
from clipze_worker.paths import SOURCE_THUMBNAIL_FILE_NAME, ensure_job_dir
from clipze_worker.pipeline import prepare
from clipze_worker.pipeline.types import MediaInfo, SourceMetadata
from clipze_worker.progress import ProgressReporter

JOB_ID = "abcdef123456"


class RecordingSink:
    def __init__(self) -> None:
        self.updates: list[object] = []

    def send_progress(self, job_id: str, update: object) -> None:
        assert job_id == JOB_ID
        self.updates.append(update)


class FakeDownloader:
    def __init__(self, metadata: SourceMetadata | None = None) -> None:
        self.metadata = metadata
        self.fetched_urls: list[str] = []
        self.downloaded_urls: list[str] = []

    def fetch_metadata(
        self, url: str, cancel: threading.Event
    ) -> SourceMetadata | None:
        self.fetched_urls.append(url)
        return self.metadata

    def download(self, url, job_dir, cancel, on_fraction):
        self.downloaded_urls.append(url)
        on_fraction(1.0)
        path = job_dir / "source.mp4"
        path.write_bytes(b"video")
        return path


def make_media_info() -> MediaInfo:
    return MediaInfo(
        duration_seconds=10.0,
        width=640,
        height=360,
        fps=30.0,
        has_video=True,
        has_audio=True,
        video_codec="h264",
        audio_codec="aac",
        pixel_format="yuv420p",
    )


def test_url_prepare_reports_source_title_and_thumbnail(settings, monkeypatch) -> None:
    source_dir = ensure_job_dir(settings, JOB_ID)
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())
    downloader = FakeDownloader(
        SourceMetadata(
            title="  Judul   Video\nAsli  ",
            thumbnail_url="https://example.com/thumb.jpg",
        )
    )

    monkeypatch.setattr(
        prepare, "_download_thumbnail_bytes", lambda url, cancel: b"image"
    )

    def save_jpeg(content: bytes, destination: Path) -> bool:
        assert content == b"image"
        destination.write_bytes(b"jpeg")
        return True

    monkeypatch.setattr(prepare, "_save_thumbnail_jpeg", save_jpeg)
    monkeypatch.setattr(prepare, "probe_media", lambda *args: make_media_info())

    result = prepare.prepare_source(
        settings,
        JobPayload(
            jobId=JOB_ID,
            inputType="url",
            sourceUrl="https://example.com/video",
        ),
        source_dir,
        downloader,
        threading.Event(),
        reporter,
    )

    assert result.path == source_dir / "source.mp4"
    assert downloader.fetched_urls == ["https://example.com/video"]
    assert downloader.downloaded_urls == ["https://example.com/video"]
    assert (source_dir / SOURCE_THUMBNAIL_FILE_NAME).exists()

    titled = [update for update in sink.updates if update.title is not None]
    assert len(titled) == 1
    assert titled[0].title == "Judul Video Asli"
    assert titled[0].thumbnailPath == SOURCE_THUMBNAIL_FILE_NAME


def test_url_prepare_metadata_failure_is_non_fatal(settings, monkeypatch) -> None:
    class FailingDownloader(FakeDownloader):
        def fetch_metadata(self, url, cancel):
            raise RuntimeError("metadata down")

    source_dir = ensure_job_dir(settings, JOB_ID)
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())
    downloader = FailingDownloader()
    monkeypatch.setattr(prepare, "probe_media", lambda *args: make_media_info())

    result = prepare.prepare_source(
        settings,
        JobPayload(
            jobId=JOB_ID,
            inputType="url",
            sourceUrl="https://example.com/video",
        ),
        source_dir,
        downloader,
        threading.Event(),
        reporter,
    )

    assert result.path == source_dir / "source.mp4"
    assert all(update.title is None for update in sink.updates)
    assert all(update.thumbnailPath is None for update in sink.updates)
    assert not (source_dir / SOURCE_THUMBNAIL_FILE_NAME).exists()


def test_upload_prepare_extracts_source_thumbnail(settings, monkeypatch) -> None:
    source_dir = ensure_job_dir(settings, JOB_ID)
    (source_dir / "source.mp4").write_bytes(b"video")
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())
    captured_at: list[float] = []

    def fake_create_thumbnail(
        settings_arg, source, destination, at_seconds, cancel
    ) -> bool:
        captured_at.append(at_seconds)
        destination.write_bytes(b"jpeg")
        return True

    monkeypatch.setattr(
        prepare, "create_source_thumbnail", fake_create_thumbnail
    )
    monkeypatch.setattr(prepare, "probe_media", lambda *args: make_media_info())

    result = prepare.prepare_source(
        settings,
        JobPayload(
            jobId=JOB_ID,
            inputType="upload",
            sourcePath=f"jobs/{JOB_ID}/source.mp4",
        ),
        source_dir,
        FakeDownloader(),
        threading.Event(),
        reporter,
    )

    assert result.path == source_dir / "source.mp4"
    assert captured_at == [1.0]
    assert (source_dir / SOURCE_THUMBNAIL_FILE_NAME).exists()
    reported = [u for u in sink.updates if u.thumbnailPath is not None]
    assert len(reported) == 1
    assert reported[0].thumbnailPath == SOURCE_THUMBNAIL_FILE_NAME
    assert all(update.title is None for update in sink.updates)


def test_build_source_preview_returns_title_and_jpeg(monkeypatch) -> None:
    downloader = FakeDownloader(
        SourceMetadata(
            title="  Judul   Video ",
            thumbnail_url="https://example.com/thumb.jpg",
        )
    )
    monkeypatch.setattr(
        prepare, "_download_thumbnail_bytes", lambda url, cancel: b"image"
    )
    monkeypatch.setattr(
        prepare, "_encode_thumbnail_jpeg", lambda content: b"jpeg-bytes"
    )

    title, thumbnail = prepare.build_source_preview(
        "https://example.com/video", downloader
    )

    assert title == "Judul Video"
    assert thumbnail == b"jpeg-bytes"
    assert downloader.fetched_urls == ["https://example.com/video"]


def test_build_source_preview_is_best_effort(monkeypatch) -> None:
    class FailingDownloader(FakeDownloader):
        def fetch_metadata(self, url, cancel):
            raise RuntimeError("metadata down")

    title, thumbnail = prepare.build_source_preview(
        "https://example.com/video", FailingDownloader()
    )

    assert title is None
    assert thumbnail is None


def test_upload_prepare_thumbnail_failure_is_non_fatal(settings, monkeypatch) -> None:
    source_dir = ensure_job_dir(settings, JOB_ID)
    (source_dir / "source.mp4").write_bytes(b"video")
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())

    monkeypatch.setattr(
        prepare, "create_source_thumbnail", lambda *args, **kwargs: False
    )
    monkeypatch.setattr(prepare, "probe_media", lambda *args: make_media_info())

    result = prepare.prepare_source(
        settings,
        JobPayload(
            jobId=JOB_ID,
            inputType="upload",
            sourcePath=f"jobs/{JOB_ID}/source.mp4",
        ),
        source_dir,
        FakeDownloader(),
        threading.Event(),
        reporter,
    )

    assert result.path == source_dir / "source.mp4"
    assert all(update.thumbnailPath is None for update in sink.updates)
