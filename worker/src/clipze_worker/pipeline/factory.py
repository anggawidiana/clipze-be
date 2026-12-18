from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from .adapters import (
    CloudflareClient,
    Downloader,
    LlmClient,
    Transcriber,
    WhisperTranscriber,
    YtDlpDownloader,
)


@dataclass
class PipelineComponents:
    downloader: Downloader
    transcriber: Transcriber
    llm: LlmClient

    def close(self) -> None:
        close = getattr(self.llm, "close", None)

        if callable(close):
            close()


def build_components(settings: Settings) -> PipelineComponents:
    return PipelineComponents(
        downloader=YtDlpDownloader(),
        transcriber=WhisperTranscriber(settings),
        llm=CloudflareClient(settings),
    )
