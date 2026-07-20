#!/usr/bin/env bash
# Switch speech engine in config.yaml: piper | xtts
set -euo pipefail

ENGINE="${1:-}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CFG="${ROOT}/config.yaml"

if [[ "${ENGINE}" != "piper" && "${ENGINE}" != "xtts" ]]; then
  echo "Usage: $0 piper|xtts"
  exit 1
fi

if [[ ! -f "${CFG}" ]]; then
  echo "Missing ${CFG} — copy config.example.yaml first"
  exit 1
fi

python3 <<PY
from pathlib import Path
import re

cfg = Path("${CFG}")
text = cfg.read_text()
if re.search(r"^tts:\s*$", text, re.M):
    text = re.sub(r"(?m)^  engine:.*", f"  engine: {ENGINE}", text)
else:
    text = "tts:\n  engine: ${ENGINE}\n\n" + text
cfg.write_text(text)
print("set tts.engine=${ENGINE} in", cfg)
PY

if systemctl is-enabled speech.service >/dev/null 2>&1; then
  sudo systemctl restart speech.service
  systemctl is-active speech.service
else
  echo "speech.service not installed — restart your process manually"
fi
