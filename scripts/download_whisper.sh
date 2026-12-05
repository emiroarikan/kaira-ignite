#!/usr/bin/env bash
# Fetch the Whisper model into models/whisper/ (run once on the Jetson before the venue, needs internet).
# Usage: bash scripts/download_whisper.sh [tiny.en|base.en|small.en]
set -euo pipefail
cd "$(dirname "$0")/.."
MODEL="${1:-${STT_MODEL:-tiny.en}}"
PY=python; [ -x .venv/bin/python ] && PY=.venv/bin/python; PY="${PYTHON:-$PY}"
"$PY" - "$MODEL" <<'PY'
import sys
from faster_whisper import WhisperModel
WhisperModel(sys.argv[1], device="cpu", compute_type="int8", download_root="models/whisper")
print("model", sys.argv[1], "ready in models/whisper/")
PY
