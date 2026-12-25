from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

logger = logging.getLogger(__name__)

FACE_SCORE_THRESHOLD = 0.6
NMS_THRESHOLD = 0.3
TOP_K = 5000
DEFAULT_FACE_MODEL_PATH = (
    Path(__file__).resolve().parent.parent
    / "models"
    / "face_detection_yunet_2023mar.onnx"
)


@dataclass(frozen=True)
class FaceBox:
    """Face bounding box in pixels of the frame it was detected in."""

    x: float
    y: float
    width: float
    height: float
    score: float

    @property
    def area(self) -> float:
        return self.width * self.height


class FaceDetector(Protocol):
    def detect(self, frame_bgr: np.ndarray) -> list[FaceBox]: ...


class NullFaceDetector:
    """Detector that never finds a face; useful for tests and fallbacks."""

    def detect(self, frame_bgr: np.ndarray) -> list[FaceBox]:
        return []


class YuNetFaceDetector:
    """YuNet face detector backed by OpenCV's `FaceDetectorYN`.

    OpenCV and the model are loaded lazily. When either is unavailable the
    detector logs a warning once and returns no faces, which makes smart reframe
    fall back to blur-fill instead of failing the Job.
    """

    def __init__(
        self,
        model_path: Path | str | None = None,
        score_threshold: float = FACE_SCORE_THRESHOLD,
    ) -> None:
        self._model_path = Path(model_path) if model_path else DEFAULT_FACE_MODEL_PATH
        self._score_threshold = score_threshold
        self._cv2: Any | None = None
        self._detector: Any | None = None
        self._input_size: tuple[int, int] | None = None
        self._unavailable = False
        self._warned = False

    def _load(self) -> Any | None:
        if self._detector is not None or self._unavailable:
            return self._detector

        try:
            import cv2

            if not self._model_path.is_file():
                raise FileNotFoundError(self._model_path.name)

            self._detector = cv2.FaceDetectorYN.create(
                str(self._model_path),
                "",
                (320, 320),
                self._score_threshold,
                NMS_THRESHOLD,
                TOP_K,
            )
            self._cv2 = cv2
        except Exception as error:  # pragma: no cover - depends on local install
            self._unavailable = True
            if not self._warned:
                self._warned = True
                logger.warning(
                    "Detektor wajah tidak tersedia (%s); "
                    "smart reframe memakai blur-fill.",
                    type(error).__name__,
                )

        return self._detector

    def detect(self, frame_bgr: np.ndarray) -> list[FaceBox]:
        detector = self._load()

        if detector is None:
            return []

        height, width = frame_bgr.shape[:2]

        if self._input_size != (width, height):
            detector.setInputSize((width, height))
            self._input_size = (width, height)

        try:
            _, faces = detector.detect(frame_bgr)
        except Exception as error:  # pragma: no cover - depends on OpenCV runtime
            if not self._warned:
                self._warned = True
                logger.warning(
                    "Deteksi wajah gagal (%s); sampel dianggap tanpa wajah.",
                    type(error).__name__,
                )
            return []

        if faces is None:
            return []

        boxes: list[FaceBox] = []

        for row in faces:
            score = float(row[-1])
            face_width = float(row[2])
            face_height = float(row[3])

            if score < self._score_threshold or face_width <= 0 or face_height <= 0:
                continue

            boxes.append(
                FaceBox(
                    x=float(row[0]),
                    y=float(row[1]),
                    width=face_width,
                    height=face_height,
                    score=score,
                )
            )

        return boxes
