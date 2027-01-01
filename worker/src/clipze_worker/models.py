from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

JOB_ID_PATTERN = re.compile(r"^[a-f0-9]{12}$")

Stage = Literal["prepare", "transcribe", "analyze", "render"]
SubtitlePreset = Literal["none", "bold", "clean", "classic"]


class InputType(StrEnum):
    upload = "upload"
    url = "url"


class CampaignCtaTiming(StrEnum):
    end = "end"
    full = "full"


class CampaignOptions(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(default="Campaign", max_length=80)
    brief: str = Field(default="", max_length=4000)
    minDurationSeconds: int = Field(ge=5, le=180)
    maxDurationSeconds: int = Field(ge=5, le=180)
    requiredHashtags: list[Annotated[str, Field(max_length=31)]] = Field(
        default_factory=list, max_length=10
    )
    captionMode: Literal["ai", "template"] = "ai"
    captionTemplate: str | None = Field(default=None, max_length=1000)
    ctaText: str | None = Field(default=None, max_length=160)
    ctaTiming: CampaignCtaTiming = CampaignCtaTiming.end
    hookMaxPercent: int | None = Field(default=None, ge=10, le=100)
    logoFile: str | None = Field(default=None, max_length=255)
    posterFile: str | None = Field(default=None, max_length=255)

    @field_validator("logoFile", "posterFile")
    @classmethod
    def _validate_asset_file_name(cls, value: str | None) -> str | None:
        if value is None:
            return None

        if (
            not value
            or value in {".", ".."}
            or "/" in value
            or "\\" in value
            or ".." in value
            or "\x00" in value
        ):
            raise ValueError("Nama file aset campaign harus berupa nama file polos.")

        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> CampaignOptions:
        if self.minDurationSeconds >= self.maxDurationSeconds:
            raise ValueError(
                "minDurationSeconds harus lebih kecil dari maxDurationSeconds."
            )

        if self.captionMode == "template" and (
            self.captionTemplate is None or not self.captionTemplate.strip()
        ):
            raise ValueError("captionTemplate wajib diisi saat captionMode template.")

        return self


class JobOptions(BaseModel):
    model_config = ConfigDict(extra="ignore")

    durationSeconds: Literal[15, 30, 60] | None = None
    language: Literal["auto", "id", "en"] | None = None
    aspectRatio: Literal["9:16", "1:1", "16:9"] | None = None
    framingMode: Literal["pad", "smart", "blur"] | None = None
    clipTemplate: Literal["none", "title_card"] | None = None
    subtitlePreset: SubtitlePreset | None = None
    campaign: CampaignOptions | None = None


class JobPayload(BaseModel):
    """Payload sent by NestJS to `POST /internal/jobs`."""

    model_config = ConfigDict(extra="ignore")

    jobId: str
    inputType: InputType
    sourcePath: str | None = None
    sourceUrl: str | None = None
    options: JobOptions = Field(default_factory=JobOptions)

    @field_validator("jobId")
    @classmethod
    def _validate_job_id(cls, value: str) -> str:
        if not JOB_ID_PATTERN.fullmatch(value):
            raise ValueError("jobId harus 12 karakter heksadesimal.")
        return value

    @field_validator("sourceUrl")
    @classmethod
    def _validate_source_url(cls, value: str | None) -> str | None:
        if value is None:
            return None

        trimmed = value.strip()
        lowered = trimmed.lower()

        if not (lowered.startswith("http://") or lowered.startswith("https://")):
            raise ValueError("sourceUrl harus berupa URL HTTP/HTTPS.")

        return trimmed

    @model_validator(mode="after")
    def _validate_source(self) -> JobPayload:
        if self.inputType is InputType.upload:
            if not self.sourcePath or self.sourceUrl:
                raise ValueError("Job upload harus memiliki sourcePath saja.")
        else:
            if not self.sourceUrl or self.sourcePath:
                raise ValueError("Job URL harus memiliki sourceUrl saja.")

        return self


class SourcePreviewRequest(BaseModel):
    """Payload sent by NestJS to `POST /internal/source-preview`."""

    model_config = ConfigDict(extra="ignore")

    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        trimmed = value.strip()
        lowered = trimmed.lower()

        if not (lowered.startswith("http://") or lowered.startswith("https://")):
            raise ValueError("url harus berupa URL HTTP/HTTPS.")

        return trimmed


class SourcePreviewResponse(BaseModel):
    title: str | None = None
    thumbnailUrl: str | None = None


class ProgressCallback(BaseModel):
    stage: Stage
    progress: int = Field(ge=0, le=100)
    sourceDurationSeconds: int | None = Field(default=None, ge=1)
    title: str | None = Field(default=None, max_length=200)
    thumbnailPath: str | None = Field(default=None, max_length=255)


class ClipCallback(BaseModel):
    order: int = Field(ge=1)
    title: str | None = Field(default=None, max_length=200)
    reason: str | None = Field(default=None, max_length=1000)
    score: int = Field(ge=1, le=10)
    startSeconds: float = Field(ge=0)
    endSeconds: float = Field(ge=0)
    fileName: str = Field(min_length=1, max_length=255)
    caption: str | None = Field(default=None, max_length=1000)
    hashtags: list[Annotated[str, Field(max_length=31)]] = Field(
        default_factory=list, max_length=10
    )

    @field_validator("fileName")
    @classmethod
    def _validate_file_name(cls, value: str) -> str:
        if value in {".", ".."} or "/" in value or "\\" in value or "\x00" in value:
            raise ValueError("fileName harus berupa nama file tanpa direktori.")
        return value

    @model_validator(mode="after")
    def _validate_range(self) -> ClipCallback:
        if self.endSeconds <= self.startSeconds:
            raise ValueError("endSeconds harus lebih besar dari startSeconds.")
        return self


class ClipsCallback(BaseModel):
    clips: list[ClipCallback] = Field(min_length=1, max_length=100)


class CompleteCallback(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    thumbnailPath: str | None = Field(default=None, max_length=255)
    engine: str | None = Field(default=None, max_length=100)


class FailCallback(BaseModel):
    message: str = Field(min_length=1, max_length=500)


class AckResponse(BaseModel):
    accepted: bool
    message: str | None = None
