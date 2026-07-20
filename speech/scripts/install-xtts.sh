#!/usr/bin/env bash
# Install Coqui XTTS-v2 into the speech venv (optional local engine).
# Prefer remote XTTS (tts-host) in production; this is for offline/local mode.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="${ROOT}/.venv"
VOICES="${ROOT}/voices"
REF="${VOICES}/reference_speaker.wav"

if [[ ! -x "${VENV}/bin/pip" ]]; then
  python3 -m venv "${VENV}"
fi

echo "=== Installing CPU PyTorch + coqui-tts in ${VENV} ==="
"${VENV}/bin/pip" install --upgrade pip
# PyTorch 2.9+ may pull CUDA extras — pin for CPU hosts.
"${VENV}/bin/pip" install "torch<2.9" "torchaudio<2.9" --index-url https://download.pytorch.org/whl/cpu
"${VENV}/bin/pip" install "transformers>=4.46,<5" "coqui-tts>=0.24.0,<0.28"
"${VENV}/bin/pip" install -r "${ROOT}/requirements.txt"

mkdir -p "${VOICES}"

if [[ ! -f "${REF}" ]]; then
  echo "=== Need a short English reference WAV at ${REF} ==="
  PIPER_MODEL="${ROOT}/models/en_US-lessac-medium.onnx"
  if command -v piper >/dev/null 2>&1 && [[ -f "${PIPER_MODEL}" ]]; then
    echo "This is the house announcement reference voice." \
      | piper -m "${PIPER_MODEL}" --output_file "${REF}" --length_scale 1.0
    echo "reference wav: ${REF}"
  else
    echo "WARN: Place a 3–6s English reference wav at ${REF} (not committed)."
    exit 1
  fi
fi

echo "=== Warmup XTTS (downloads model on first run) ==="
COQUI_TOS_AGREED=1 "${VENV}/bin/python" <<PY
from pathlib import Path
from TTS.api import TTS

ref = "${REF}"
tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2", gpu=False)
out = Path("${ROOT}/xtts_warmup.wav")
tts.tts_to_file(
    text="Speech service online.",
    file_path=str(out),
    speaker_wav=ref,
    language="en",
)
print("warmup ok:", out, "bytes", out.stat().st_size)
out.unlink(missing_ok=True)
PY

echo "Done. Set config.yaml tts.engine to xtts (mode: local or remote) and start the service."
