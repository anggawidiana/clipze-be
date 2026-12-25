# Bundled model

- `face_detection_yunet_2023mar.onnx` — YuNet face detector from the
  [OpenCV Model Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet),
  downloaded from the `main` branch on 25 December 2026.
- License: MIT (see `LICENSE` in this directory), Copyright (c) 2020 Shiqi Yu.

Used by `clipze_worker.pipeline.faces.YuNetFaceDetector` for smart reframe
subject detection. Override the path with `REFRAME_FACE_MODEL_PATH` if needed.
