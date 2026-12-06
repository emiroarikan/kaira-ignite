#!/usr/bin/env bash
# One command for the demo: checks every part, fixes what it can, tells you which cable or phone step is still
# yours, then starts the station (hub + 7" screen) through scripts/run_station.sh. Run it ON THE JETSON.
#
#   scripts/demo.sh --phone ws://<phone-ip>:8765/ws     # the real demo
#   scripts/demo.sh                                       # phone URL from EARABLE_WS_URL in .env
#   scripts/demo.sh --mock                                # rehearsal with fake parts (works on the Mac too)
#   scripts/demo.sh --check                               # only the checks, start nothing
#
# Options: --phone URL, --mock, --check, --yes (do not ask, start anyway), --update (git pull --rebase first),
#          --no-oak, --no-sound (skip the spoken test), --skip-prebake, --with-reminders (keep config/reminders.json)
# Everything it prints is also saved to ~/kaira-demo.log.
set -uo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-.venv/bin/python}"
PHONE=""; MOCK=0; CHECK=0; YES=0; UPDATE=0; NOOAK=0; NOSOUND=0; NOPREBAKE=0; REMINDERS=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --phone) PHONE="$2"; shift 2 ;;
    --mock) MOCK=1; shift ;;
    --check) CHECK=1; shift ;;
    --yes) YES=1; shift ;;
    --update) UPDATE=1; shift ;;
    --no-oak) NOOAK=1; shift ;;
    --no-sound) NOSOUND=1; shift ;;
    --skip-prebake) NOPREBAKE=1; shift ;;
    --with-reminders) REMINDERS=1; shift ;;
    -h|--help) sed -n 2,12p "$0"; exit 0 ;;
    *) echo "unknown option $1 (see --help)"; exit 2 ;;
  esac
done
exec > >(tee -a "$HOME/kaira-demo.log") 2>&1

BAD=0; WARN=0; TODO=()
ok()   { echo "  [ ok ] $*"; }
warn() { echo "  [warn] $*"; WARN=$((WARN+1)); }
bad()  { echo "  [FAIL] $*"; BAD=$((BAD+1)); }
todo() { TODO+=("$*"); }
envval() { local v="${!1:-}"; [[ -z "$v" ]] && v="$(grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2-)"; echo "$v"; }  # never printed for keys
IS_MAC=0; [[ "$(uname)" == "Darwin" ]] && IS_MAC=1
if [[ "$IS_MAC" == 0 ]]; then  # over ssh these are unset: the screen and PulseAudio (the speaker, AUDIO_DEVICE=kaira) live in the desktop session
  export DISPLAY="${DISPLAY:-:0}"
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
fi

echo "=== KAIRA demo start $(date '+%a %d %b %H:%M:%S') ==="

echo "== 1. code and python"
if [[ ! -x "$PY" ]]; then bad "no $PY: run  bash scripts/setup_jetson.sh  (or python -m venv .venv && pip install -r requirements.txt)"; exit 1; fi
if [[ "$UPDATE" == 1 ]]; then git pull --rebase -q && ok "git pull done" || warn "git pull failed (local changes?), going on with what is here"; fi
ok "$(git log -1 --format='%h %s' | cut -c1-70)  ($(git rev-parse --abbrev-ref HEAD))"
[[ -n "$(git status --porcelain 2>/dev/null | grep -v '^??')" ]] && warn "uncommitted changes in the repo (fine for a rehearsal, commit before the real demo)"
[[ -f .env ]] || { warn "no .env: copy .env.example to .env and fill it"; cp .env.example .env; }

echo "== 2. settings (.env)"
TTS="$(envval TTS_BACKEND)"; STT="$(envval STT_BACKEND)"; MICB="$(envval MIC_BACKEND)"; LLMB="$(envval LLM_BACKEND)"
[[ -z "$PHONE" ]] && PHONE="$(envval EARABLE_WS_URL)"
[[ "$PHONE" == *"<phone-ip>"* ]] && PHONE=""
echo "  voice=${TTS:-mock}  listen=${STT:-mock}  mic=${MICB:-auto}  words=${LLMB:-templates}  phone=${PHONE:-none}"
if [[ "$MOCK" == 0 ]]; then
  [[ "$TTS" == "elevenlabs" && -z "$(envval ELEVENLABS_API_KEY)" ]] && bad "TTS_BACKEND=elevenlabs but ELEVENLABS_API_KEY is empty in .env (Piper will be the fallback)"
  [[ "$TTS" == "mock" || -z "$TTS" ]] && warn "TTS_BACKEND is mock: the station will not speak (set elevenlabs or piper in .env)"
  [[ "$STT" != "whisper" && "$STT" != "elevenlabs" ]] && warn "STT_BACKEND=${STT:-mock}: the station cannot hear \"Kaira, ...\" (set elevenlabs)"
  [[ "$STT" == "elevenlabs" && -z "$(envval ELEVENLABS_API_KEY)" ]] && bad "STT_BACKEND=elevenlabs needs ELEVENLABS_API_KEY"
  [[ "$LLMB" == "elevenlabs" && -z "$(envval ELEVENLABS_AGENT_ID)" ]] && warn "LLM_BACKEND=elevenlabs needs ELEVENLABS_AGENT_ID: fixed sentences are used instead"
  [[ "$STT" == "whisper" ]] && ! ls models/whisper >/dev/null 2>&1 && bad "STT_BACKEND=whisper but models/whisper is empty: bash scripts/download_whisper.sh (internet)"
  [[ "$LLMB" == "claude" && -z "$(envval LLM_API_KEY)" ]] && warn "LLM_BACKEND=claude but LLM_API_KEY is empty: fixed sentences are used instead"
  [[ -z "$(envval N8N_WEBHOOK_URL)" ]] && warn "no N8N_WEBHOOK_URL: the family alert is only simulated (the screen says so). Do not claim a real call"
fi

echo "== 3. network and phone"
MYIP="$("$PY" - <<'EOF' 2>/dev/null
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.connect(("10.255.255.255", 1)); print(s.getsockname()[0])
except OSError:
    print("")
EOF
)"
if [[ -n "$MYIP" ]]; then ok "this station: $MYIP"; else bad "no network address: join the phone's hotspot  (nmcli dev wifi connect <hotspot> password <pw>)"; todo "Phone: switch the hotspot on, join it with the Jetson"; fi
if [[ "$MOCK" == 0 ]]; then
  if [[ -z "$PHONE" ]]; then
    bad "no phone URL: pass --phone ws://<phone-ip>:8765/ws or set EARABLE_WS_URL"
    todo "Phone: OpenWearables app > Settings > Connectors > Network Connector ON, note the IP it shows"
  else
    HP="$("$PY" -c "from urllib.parse import urlparse as u; p=u('$PHONE'); print(p.hostname, p.port or 8765)")"
    if "$PY" -c "import socket,sys; socket.create_connection(('${HP% *}', int('${HP#* }')), 3).close()" 2>/dev/null; then
      ok "phone relay answers at ${HP% *}:${HP#* }"
    else
      bad "phone relay not reachable at ${HP% *}:${HP#* } (app open in the foreground? same network? screen on?)"
      todo "Phone: open the OpenWearables app, connect the earphone, switch the Network Connector on, keep the screen on"
    fi
  fi
fi

if [[ "$MOCK" == 1 ]]; then
  export STT_BACKEND=mock LLM_BACKEND=templates
  TTS=mock
fi

echo "== 4. parts (hub.doctor)"
DOC="$(TTS_BACKEND="${TTS:-mock}" "$PY" -m hub.doctor ${PHONE:+--phone "$PHONE"} 2>&1)"
echo "$DOC" | grep -E "FAIL|warn" | sed 's/^/  /'
if [[ "$MOCK" == 0 ]]; then
  echo "$DOC" | grep -q "FAIL.*OAK" && { bad "OAK camera not found"; todo "Camera: OAK-D Lite in a USB 3 port with the SHORT original cable (USB-C end into the camera)"; }
  echo "$DOC" | grep -q "FAIL.*speaker" && todo "Speaker: Hama plug in the screen's 3.5 mm headphone jack, USB-A of the Hama into a Jetson USB port for power, volume up"
  echo "$DOC" | grep -qi "FAIL.*phone relay" && todo "Phone: the OpenWearables app must be IN FRONT with the screen on (Android pauses it in the background, the relay then times out). With the microphone page in Chrome too, use split screen so both are visible"
  echo "$DOC" | grep -qi "FAIL.*microphone" && todo "Microphone: open https://${MYIP:-<jetson-ip>}:$(envval PHONE_MIC_PORT | sed 's/^$/8443/')/ on the phone, tap Start microphone (first time: Advanced, Proceed)"
fi
if [[ "$IS_MAC" == 0 ]] && command -v xrandr >/dev/null; then
  if xrandr 2>/dev/null | grep -q " connected"; then ok "screen connected"
  else warn "no screen found (is the desktop logged in on the Jetson?)"; todo "Screen: DisplayPort-to-HDMI cable into the Jetson, power to the screen, USB cable for touch"; fi
fi

echo "== 5. sound"
if [[ "$NOSOUND" == 0 && "$MOCK" == 0 ]]; then
  if TTS_BACKEND="${TTS:-mock}" "$PY" -m voice "The station is getting ready." -o /tmp/kaira_check.wav >/dev/null 2>&1; then
    if [[ "$IS_MAC" == 1 ]]; then afplay /tmp/kaira_check.wav; PLAYED=$?
    elif ! command -v aplay >/dev/null; then PLAYED=1; echo "  aplay missing: sudo apt install alsa-utils"
    else AD="$(envval AUDIO_DEVICE)"; aplay -q ${AD:+-D "$AD"} /tmp/kaira_check.wav 2>/dev/null; PLAYED=$?; fi
    [[ "$PLAYED" == 0 ]] && ok "played a test sentence: did you HEAR it? (if not: Hama volume, plug in the screen's jack)" || bad "could not play sound (AUDIO_DEVICE in .env, aplay -l)"
  else warn "could not make the test sentence (voice backend); the hub falls back to the log"; fi
fi

echo "== 6. offline voice cache"
if [[ "$NOPREBAKE" == 0 && "$TTS" == "elevenlabs" && -n "$(envval ELEVENLABS_API_KEY)" && "$MOCK" == 0 ]]; then
  OUT="$("$PY" scripts/prebake_voice.py 2>&1 | tail -3)"; echo "$OUT" | sed 's/^/  /'
  echo "$OUT" | grep -q "FAIL" && warn "some sentences are not cached (no internet?): they need the cloud during the demo"
else echo "  skipped"; fi


echo
echo "================ SUMMARY: $BAD problem(s), $WARN warning(s) ================"
if [[ ${#TODO[@]} -gt 0 ]]; then
  echo "Hands needed (physical):"; printf '  - %s\n' "${TODO[@]}" | awk '!seen[$0]++'
fi
cat <<EOF
Always (people and gear):
  - Earphone in the ear, snug (the pulse needs skin contact), battery charged. Wear it ~60 s before the stress beat so the baseline is learned.
  - 19 V supply on the Jetson, screen powered, enclosure not covering the camera.
  - Camera sees the demo spot and a floor mat for the fall beat; room lit; one clear spot to stand.
  - Phone: hotspot on, screen on and unlocked, app in the foreground. If you use the phone microphone, put the app and Chrome side by side (split screen): a backgrounded app stops the heart rate, a backgrounded page stops the microphone. Mic page: https://${MYIP:-<jetson-ip>}:$(envval PHONE_MIC_PORT | sed 's/^$/8443/')/ (tap Start microphone).
  - Say "Kaira, ..." to talk. Wait ~30 s after a fall rehearsal before the next one (re-arm delay).
EOF
[[ "$CHECK" == 1 ]] && { echo "(--check: nothing started)"; exit "$BAD"; }
if [[ "$BAD" -gt 0 && "$YES" == 0 ]]; then
  if [[ -t 0 ]]; then read -r -p "There are problems. Start anyway? [y/N] " a; [[ "$a" =~ ^[Yy] ]] || { echo "not started"; exit 1; }
  else echo "problems and no terminal: not started (use --yes)"; exit 1; fi
fi

echo "== 7. clean start"
if pgrep -f "python.* -m hub" >/dev/null 2>&1; then pkill -f "python.* -m hub"; sleep 1; ok "stopped an old hub"; fi
[[ "$IS_MAC" == 0 ]] && pkill -f "chromium.*--kiosk" 2>/dev/null
if [[ "$REMINDERS" == 0 ]]; then mkdir -p models; echo "[]" > models/reminders_demo.json; export REMINDERS_FILE="$PWD/models/reminders_demo.json"; ok "reminders off, nothing fires mid-pitch (--with-reminders to keep them)"; fi

ARGS=()
if [[ "$MOCK" == 1 ]]; then ARGS+=(--mock); else [[ -n "$PHONE" ]] && ARGS+=(--phone "$PHONE"); fi
[[ "$NOOAK" == 1 || "$MOCK" == 1 && "$IS_MAC" == 1 ]] && ARGS+=(--no-oak)
[[ "$MOCK" == 0 && ( "$STT" == "whisper" || "$STT" == "elevenlabs" ) ]] && ARGS+=(--listen)
echo "== starting: scripts/run_station.sh ${ARGS[*]}"
exec scripts/run_station.sh "${ARGS[@]}"
