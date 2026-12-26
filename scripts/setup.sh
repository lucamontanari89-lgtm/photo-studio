#!/usr/bin/env bash
# One-time setup for the photo-studio tools in a cloud workspace (Linux).
# Creates ~/.photo-studio/venv (Python 3.11, pinned packages) and downloads the model files
# into ~/.photo-studio/models. Safe to re-run: it skips what is already there.
# Prints the interpreter to use as the last line: PYTHON=<path>
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="${PHOTO_STUDIO_HOME:-$HOME/.photo-studio}"
VENV="$HOME_DIR/venv"; MODELS="$HOME_DIR/models"
mkdir -p "$HOME_DIR" "$MODELS"
if [ ! -x "$VENV/bin/python" ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv -q --python 3.11 "$VENV"
  else
    python3.11 -m venv "$VENV"
  fi
fi
if ! "$VENV/bin/python" -c "import mediapipe, cv2, onnxruntime, scipy, pillow_heif" 2>/dev/null; then
  if command -v uv >/dev/null 2>&1; then
    uv pip install -q --python "$VENV/bin/python" -r "$HERE/requirements.txt"
  else
    "$VENV/bin/python" -m pip install -q -r "$HERE/requirements.txt"
  fi
fi
fetch() {  # name url
  [ -s "$MODELS/$1" ] || curl -fsSL --retry 2 -o "$MODELS/$1" "$2" || echo "warning: could not download $1 (the scan still runs without it)" >&2
}
fetch yunet_n_640_640.onnx https://raw.githubusercontent.com/ShiqiYu/libfacedetection.train/master/onnx/yunet_n_640_640.onnx
fetch mobilenetv2-12.onnx https://media.githubusercontent.com/media/onnx/models/main/validated/vision/classification/mobilenet/model/mobilenetv2-12.onnx
fetch synset.txt https://raw.githubusercontent.com/onnx/models/main/validated/vision/classification/synset.txt
# darktable renders the colour looks (looks/darktable); without it only Natural is offered
if ! command -v darktable-cli >/dev/null 2>&1; then
  (apt-get install -y -q darktable >/dev/null 2>&1 || (apt-get update -q >/dev/null 2>&1 && apt-get install -y -q darktable >/dev/null 2>&1)) \
    || echo "warning: could not install darktable (only the Natural look will be offered)" >&2
fi
echo "MODELS=$MODELS"
echo "PYTHON=$VENV/bin/python"
