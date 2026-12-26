# Third-party parts

Photo Studio downloads or calls these at setup; none is bundled except where noted.

| Part | Used for | Licence |
|---|---|---|
| darktable (called as a separate program) | rendering the colour looks | GPL-3.0 |
| `looks/darktable/*.dtstyle`, `looks/darktable/cfg/` (bundled) | the looks, built from darktable's own presets by `looks/build_styles.py` | derived from darktable presets: treat as GPL-3.0 unless advised otherwise |
| YuNet face detector (libfacedetection) | finding faces | MIT |
| MobileNetV2 (ONNX model zoo) | recognising the kind of scene | Apache-2.0 |
| MediaPipe | face landmarks (eyes, expression) | Apache-2.0 |
| OpenCV, NumPy, SciPy, Pillow, pillow-heif, ONNX Runtime | image handling | their own open licences |
| Fixture pictures | the self-check | see `selfcheck/SOURCES.md` |

The looks are inspired by in-camera colour modes and are not affiliated with any camera maker.
This list is a starting point, not legal advice: confirm each licence before publishing.
