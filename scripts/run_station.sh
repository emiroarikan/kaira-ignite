#!/usr/bin/env bash
# Start the whole station with the real parts: pre-flight check, hub, and the screen in a browser.
# Same script on the Mac and on the Jetson. Ctrl+C stops everything. See docs/RUNBOOK.md.
#
#   scripts/run_station.sh --phone ws://<phone-ip>:8765/ws          # earphone + OAK + voice
#   scripts/run_station.sh --no-oak --phone ws://...                # without the camera
#   scripts/run_station.sh --mock                                   # no hardware at all (fake parts)
#   scripts/run_station.sh --camera-window                          # also open the camera debug view
#   scripts/run_station.sh --listen --phone ws://...                # also listen: "Jonathan, where is my phone?"
#
# Options: --phone URL (or EARABLE_WS_URL in .env), --no-oak, --voice elevenlabs|piper|espeak|say|mock, --listen,
#          --mock (fake what is missing instead of leaving it out), --port N, --no-browser, --camera-window
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-.venv/bin/python}"
MODE="--live"; OAK="--oak"; VOICE=""; PHONE=""; PORT=8080; BROWSER=1; CAMWIN=0; LISTEN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --phone) PHONE="$2"; shift 2 ;;
    --no-oak) OAK=""; shift ;;
    --voice) VOICE="$2"; shift 2 ;;
    --mock) MODE="--mock"; shift ;;
    --port) PORT="$2"; shift 2 ;;
    --no-browser) BROWSER=0; shift ;;
    --camera-window) CAMWIN=1; shift ;;
    --listen) LISTEN=1; shift ;;
    -h|--help) sed -n 2,12p "$0"; exit 0 ;;
    *) echo "unknown option $1 (see --help)"; exit 2 ;;
  esac
done

# Voice: flag, else TTS_BACKEND from the environment or .env, else the best one this machine has.
if [[ -z "$VOICE" && "$MODE" == "--mock" ]]; then VOICE=mock; fi
if [[ -z "$VOICE" ]]; then
  VOICE="$(grep -E '^TTS_BACKEND=' .env 2>/dev/null | tail -1 | cut -d= -f2 || true)"
  VOICE="${TTS_BACKEND:-$VOICE}"
fi
if [[ -z "$VOICE" || "$VOICE" == "mock" && "$MODE" == "--live" ]]; then
  if [[ "$(uname)" == "Darwin" ]]; then VOICE="say"
  elif ls models/piper/*.onnx >/dev/null 2>&1 && "$PY" -c "import piper" 2>/dev/null; then VOICE="piper"
  elif command -v espeak-ng >/dev/null; then VOICE="espeak"
  else VOICE="mock"; fi
fi

if [[ "$LISTEN" == 1 && "$MODE" == "--live" && -z "${STT_BACKEND:-}" ]]; then
  STT_BACKEND="$(grep -E '^STT_BACKEND=' .env 2>/dev/null | tail -1 | cut -d= -f2 || true)"
  export STT_BACKEND="${STT_BACKEND:-elevenlabs}"
fi
if [[ "$MODE" == "--mock" ]]; then export STT_BACKEND=mock LLM_BACKEND=templates; fi

echo "== pre-flight check"
TTS_BACKEND="$VOICE" "$PY" -m hub.doctor --port "$PORT" ${PHONE:+--phone "$PHONE"} || echo "!! the check found problems (above); starting anyway"

ARGS=("$MODE" --port "$PORT" --voice "$VOICE")
[[ -n "$OAK" ]] && ARGS+=("$OAK")
[[ -n "$PHONE" ]] && ARGS+=(--phone "$PHONE")
[[ "$LISTEN" == 1 ]] && ARGS+=(--listen)
echo "== starting: python -m hub ${ARGS[*]}"
"$PY" -m hub "${ARGS[@]}" &
HUB=$!
mkdir -p models; echo "$HUB" > models/station.pid   # scripts/demo.sh uses it to stop this station on the next run
trap 'kill $HUB 2>/dev/null; wait $HUB 2>/dev/null; rm -f models/station.pid' EXIT INT TERM

for _ in $(seq 1 40); do  # wait until the screen server answers
  curl -s -o /dev/null "http://127.0.0.1:$PORT/" && break
  sleep 0.5
done
URL="http://127.0.0.1:$PORT/"
if [[ "$BROWSER" == 1 ]]; then
  if [[ "$(uname)" == "Darwin" ]]; then
    open -na "Google Chrome" --args --app="$URL" --window-size=1024,600 --new-window
    [[ "$CAMWIN" == 1 ]] && open -na "Google Chrome" --args --new-window "${URL}camera"
  else
    export DISPLAY="${DISPLAY:-:0}"
    xset s off -dpms 2>/dev/null || true   # keep the screen awake (power saving turned the Jetson's screen off)
    CHROME="$(command -v chromium-browser || command -v chromium || command -v google-chrome || true)"
    if [[ -n "$CHROME" ]]; then
      "$CHROME" --kiosk --noerrdialogs --disable-infobars --incognito --disable-translate \
        --check-for-update-interval=31536000 --overscroll-history-navigation=0 "$URL" >/dev/null 2>&1 &
      [[ "$CAMWIN" == 1 ]] && "$CHROME" --new-window "${URL}camera" >/dev/null 2>&1 &
    else
      echo "!! no Chromium found: open $URL yourself"
    fi
  fi
fi
echo "== running (screen: $URL, camera view: ${URL}camera). Ctrl+C stops."
wait $HUB
