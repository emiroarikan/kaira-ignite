#!/usr/bin/env bash
# Download a Piper voice into models/piper/ (gitignored). Usage: bash scripts/download_piper_voice.sh [en_US-lessac-medium]
set -euo pipefail
VOICE="${1:-en_US-lessac-medium}"
LANG_CODE="${VOICE%%-*}"            # en_US
LANG_FAMILY="${LANG_CODE%%_*}"      # en
REST="${VOICE#*-}"                  # lessac-medium
NAME="${REST%-*}"                   # lessac
QUALITY="${REST##*-}"               # medium
BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/${LANG_FAMILY}/${LANG_CODE}/${NAME}/${QUALITY}/${VOICE}"
DEST="$(cd "$(dirname "$0")/.." && pwd)/models/piper"
mkdir -p "$DEST"
curl -L --fail -o "$DEST/${VOICE}.onnx" "${BASE}.onnx"
curl -L --fail -o "$DEST/${VOICE}.onnx.json" "${BASE}.onnx.json"
echo "saved to $DEST"
