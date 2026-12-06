#!/usr/bin/env bash
# One command for the demo: checks every part, fixes what it can, tells you which cable or phone step is still
# yours, then starts the station (hub + 7" screen) through scripts/run_station.sh. Run it ON THE JETSON.
#
#   scripts/demo.sh                                       # the real demo: the phone relay is FOUND on the network
#   scripts/demo.sh --phone ws://<phone-ip>:8765/ws     # same, but use this phone address (tried first)
#   scripts/demo.sh --mock                                # rehearsal with fake parts (works on the Mac too)
#   scripts/demo.sh --check                               # only the checks, start nothing
#
# Options: --phone URL, --mock, --check, --yes (do not ask, start anyway), --update (git pull --rebase first),
#          --no-oak, --no-sound (skip the spoken test), --skip-prebake, --with-reminders (keep config/reminders.json)
# Everything it prints is also saved to ~/kaira-demo.log. An old station (hub, kiosk) is stopped first, so you can
# simply run it again. No ElevenLabs key or no internet: speech to text and words fall back to local ones.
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
    -h|--help) sed -n 2,13p "$0"; exit 0 ;;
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

# Stop a station left over from the last run FIRST: it still holds the OAK camera and port 8080, which would make
# every check below fail. Only this project's own processes: the pid that run_station.sh wrote, and (on the Jetson,
# where nothing else runs a hub) any "python -m hub" of this user.
stop_old_station() {
  local pidf="models/station.pid" pid found=0
  if [[ -f "$pidf" ]]; then
    pid="$(cat "$pidf" 2>/dev/null)"
    if [[ "$pid" =~ ^[0-9]+$ ]] && ps -p "$pid" -o command= 2>/dev/null | grep -q -- "-m hub"; then kill "$pid" 2>/dev/null; found=1; fi
    rm -f "$pidf"
  fi
  if [[ "$IS_MAC" == 0 ]]; then
    pgrep -u "$(id -u)" -f "[-]m hub( |$)" >/dev/null 2>&1 && { pkill -u "$(id -u)" -f "[-]m hub( |$)"; found=1; }
    pkill -u "$(id -u)" -f "chromium.*--kiosk" 2>/dev/null
  fi
  if [[ "$found" == 1 ]]; then
    for _ in 1 2 3 4 5 6 7 8 9 10; do   # up to 5 s to let go of the camera and the port, then force it
      pgrep -u "$(id -u)" -f "[-]m hub( |$)" >/dev/null 2>&1 || break; sleep 0.5
    done
    [[ "$IS_MAC" == 0 ]] && pkill -9 -u "$(id -u)" -f "[-]m hub( |$)" 2>/dev/null
    sleep 1; ok "stopped the old station (camera and port are free again)"
  fi
}
stop_old_station

echo "== 1. code and python"
if [[ ! -x "$PY" ]]; then bad "no $PY: run  bash scripts/setup_jetson.sh  (or python -m venv .venv && pip install -r requirements.txt)"; exit 1; fi
if [[ "$UPDATE" == 1 ]]; then git pull --rebase -q && ok "git pull done" || warn "git pull failed (local changes?), going on with what is here"; fi
ok "$(git log -1 --format='%h %s' | cut -c1-70)  ($(git rev-parse --abbrev-ref HEAD))"
[[ -n "$(git status --porcelain 2>/dev/null | grep -v '^??')" ]] && warn "uncommitted changes in the repo (fine for a rehearsal, commit before the real demo)"
[[ -f .env ]] || { warn "no .env: copy .env.example to .env and fill it"; cp .env.example .env; }

echo "== 2. settings (.env)"
OUT="$(envval AUDIO_OUTPUT)"; OUT="${OUT:-speaker}"
TTS="$(envval TTS_BACKEND)"; STT="$(envval STT_BACKEND)"; MICB="$(envval MIC_BACKEND)"; LLMB="$(envval LLM_BACKEND)"
[[ -z "$PHONE" ]] && PHONE="$(envval EARABLE_WS_URL)"
[[ "$PHONE" == *"<phone-ip>"* ]] && PHONE=""
# No ElevenLabs key, or no internet: do not die, use what works offline. The hub's own voice already falls back to the
# cached sentences and Piper; speech to text and the words need a switch here.
if [[ "$MOCK" == 0 ]]; then
  CLOUD=0; [[ "$TTS" == elevenlabs || "$STT" == elevenlabs || "$LLMB" == elevenlabs ]] && CLOUD=1
  if [[ "$CLOUD" == 1 ]]; then
    WHY=""
    if [[ -z "$(envval ELEVENLABS_API_KEY)" ]]; then WHY="no ELEVENLABS_API_KEY"
    elif ! "$PY" -c "import socket; socket.create_connection(('api.elevenlabs.io', 443), 4).close()" 2>/dev/null; then WHY="no internet (api.elevenlabs.io not reachable)"; fi
    if [[ -n "$WHY" ]]; then
      warn "$WHY: using local speech recognition and fixed sentences instead of ElevenLabs"
      if [[ "$STT" == elevenlabs ]]; then
        if ls models/whisper/* >/dev/null 2>&1; then export STT_BACKEND=whisper; else export STT_BACKEND=mock; warn "no models/whisper either: the station cannot hear (touchscreen and keys only). bash scripts/download_whisper.sh with internet"; fi
        STT="$STT_BACKEND"
      fi
      [[ "$LLMB" == elevenlabs ]] && { export LLM_BACKEND=templates; LLMB=templates; }
      if [[ "$TTS" == elevenlabs && -z "$(envval ELEVENLABS_API_KEY)" ]]; then
        if ls models/piper/*.onnx >/dev/null 2>&1; then TTS=piper; elif command -v espeak-ng >/dev/null; then TTS=espeak; else TTS=mock; fi
        export TTS_BACKEND="$TTS"
      fi   # with a key but no internet the hub itself falls back to the cached sentences, then Piper
    fi
  fi
fi
echo "  voice=${TTS:-mock} out=$OUT  listen=${STT:-mock}  mic=${MICB:-auto}  words=${LLMB:-templates}  phone=${PHONE:-none}"
if [[ "$MOCK" == 0 ]]; then
  [[ "$TTS" == "elevenlabs" && -z "$(envval ELEVENLABS_API_KEY)" ]] && bad "TTS_BACKEND=elevenlabs but ELEVENLABS_API_KEY is empty in .env (Piper will be the fallback)"
  [[ "$TTS" == "mock" || -z "$TTS" ]] && warn "TTS_BACKEND is mock: the station will not speak (set elevenlabs or piper in .env)"
  [[ "$STT" != "whisper" && "$STT" != "elevenlabs" ]] && warn "STT_BACKEND=${STT:-mock}: the station cannot hear \"Jonathan, ...\" (set elevenlabs)"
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
phone_up() {   # phone_up URL: does its relay port answer?
  local hp; hp="$("$PY" -c "from urllib.parse import urlparse as u; p=u('$1'); print(p.hostname, p.port or 8765)" 2>/dev/null)" || return 1
  "$PY" -c "import socket; socket.create_connection(('${hp% *}', int('${hp#* }')), 3).close()" 2>/dev/null
}
find_phone() {  # every address in this /24 with something on port 8765 (the OpenWearables relay), one per line
  "$PY" - "$MYIP" <<'PYEOF' 2>/dev/null
import socket, sys
from concurrent.futures import ThreadPoolExecutor
me = sys.argv[1]; net = me.rsplit(".", 1)[0]
def probe(i):
    ip = f"{net}.{i}"
    if ip == me: return None
    try:
        socket.create_connection((ip, 8765), 0.8).close(); return ip
    except OSError:
        return None
with ThreadPoolExecutor(128) as ex:
    for ip in ex.map(probe, range(1, 255)):
        if ip: print(ip)
PYEOF
}
PHONE_IP=""
if [[ "$MOCK" == 0 ]]; then
  if [[ -n "$PHONE" ]] && phone_up "$PHONE"; then
    :
  else
    [[ -n "$PHONE" ]] && echo "  phone relay not answering at $PHONE (old address?), looking for it on the network ..." || echo "  no phone address given, looking for the relay on ${MYIP%.*}.0/24 (port 8765) ..."
    FOUNDP=(); [[ -n "$MYIP" ]] && while IFS= read -r l; do [[ -n "$l" ]] && FOUNDP+=("$l"); done < <(find_phone)
    if [[ ${#FOUNDP[@]} -gt 0 ]]; then
      PHONE="ws://${FOUNDP[0]}:8765/ws"; ok "found the phone relay: ${FOUNDP[0]}"
      [[ ${#FOUNDP[@]} -gt 1 ]] && warn "more than one device has port 8765 open (${FOUNDP[*]}); using the first. Pass --phone ws://<ip>:8765/ws to choose"
    fi
  fi
  if [[ -z "$PHONE" ]]; then
    bad "no phone relay found on this network (and no --phone / EARABLE_WS_URL)"
    todo "Phone: same network as the Jetson. OpenWearables app > Settings > Connectors > Network Connector ON, app in front, screen on"
  elif phone_up "$PHONE"; then
    PH="$("$PY" -c "from urllib.parse import urlparse as u; print(u('$PHONE').hostname)")"
    ok "phone relay answers at $PH"; PHONE_IP="$PH"
  else
    bad "phone relay not reachable at $PHONE (app open in the foreground? same network? screen on?)"
    todo "Phone: open the OpenWearables app, connect the earphone, switch the Network Connector on, keep the screen on"
  fi
fi
if [[ -n "$PHONE_IP" ]]; then
  # The phone's microphone page may come from another address of the same phone: allow every address this
  # network knows for the relay's MAC, plus the relay itself and whatever .env already allows.
  ALLOW="$(envval PHONE_MIC_ALLOW),$PHONE_IP"
  if command -v ip >/dev/null 2>&1; then
    MAC="$(ip neigh show "$PHONE_IP" 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="lladdr"){print $(i+1); exit}}')"
    [[ -n "$MAC" ]] && ALLOW="$ALLOW,$(ip neigh show 2>/dev/null | awk -v m="$MAC" '$0 ~ m && $1 ~ /^[0-9.]+$/ {printf "%s,", $1}')"
  fi
  export PHONE_MIC_ALLOW="$(echo "$ALLOW" | tr ',' '\n' | awk 'NF && !s[$0]++' | paste -sd, -)"
  echo "  phone microphone allowed from: $PHONE_MIC_ALLOW"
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
  [[ "$OUT" != phone ]] && echo "$DOC" | grep -q "FAIL.*speaker" && todo "Speaker: Hama plug in the screen's 3.5 mm headphone jack, USB-A of the Hama into a Jetson USB port for power, volume up"
  echo "$DOC" | grep -qi "FAIL.*phone relay" && todo "Phone: the OpenWearables app must be IN FRONT with the screen on (Android pauses it in the background, the relay then times out). With the microphone page in Chrome too, use split screen so both are visible"
  echo "$DOC" | grep -qi "FAIL.*microphone" && todo "Microphone: open https://${MYIP:-<jetson-ip>}:$(envval PHONE_MIC_PORT | sed 's/^$/8443/')/ on the phone, tap Start microphone (first time: Advanced, Proceed)"
fi
if [[ "$IS_MAC" == 0 ]] && command -v xrandr >/dev/null; then
  if xrandr 2>/dev/null | grep -q " connected"; then ok "screen connected"
  else warn "no screen found (is the desktop logged in on the Jetson?)"; todo "Screen: DisplayPort-to-HDMI cable into the Jetson, power to the screen, USB cable for touch"; fi
fi

echo "== 5. sound"
if [[ "$OUT" == phone && "$MOCK" == 0 ]]; then
  ok "speech plays on the PHONE (AUDIO_OUTPUT=phone, through the microphone page): phone media volume up, page open"
  [[ "$(envval MIC_BACKEND)" != phone ]] && { bad "AUDIO_OUTPUT=phone needs MIC_BACKEND=phone (the page carries the sound)"; todo "Set MIC_BACKEND=phone (scripts/test_jetson.sh does it)"; }
elif [[ "$NOSOUND" == 0 && "$MOCK" == 0 ]]; then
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
  - Phone: hotspot on, screen on and unlocked, app in the foreground. Put the app and Chrome side by side (split screen): a backgrounded app stops the heart rate, a backgrounded page stops the microphone AND the voice (with AUDIO_OUTPUT=phone the station speaks through that page). Media volume up. Page: https://${MYIP:-<jetson-ip>}:$(envval PHONE_MIC_PORT | sed 's/^$/8443/')/ (tap Start microphone).
  - Say "Jonathan, ..." to talk. Wait ~30 s after a fall rehearsal before the next one (re-arm delay).
EOF
[[ "$CHECK" == 1 ]] && { echo "(--check: nothing started)"; exit "$BAD"; }
if [[ "$BAD" -gt 0 && "$YES" == 0 ]]; then
  if [[ -t 0 ]]; then read -r -p "There are problems. Start anyway? [y/N] " a; [[ "$a" =~ ^[Yy] ]] || { echo "not started"; exit 1; }
  else echo "problems and no terminal: not started (use --yes)"; exit 1; fi
fi

echo "== 7. clean start"
stop_old_station   # again, in case something started during the checks
if [[ "$REMINDERS" == 0 ]]; then mkdir -p models; echo "[]" > models/reminders_demo.json; export REMINDERS_FILE="$PWD/models/reminders_demo.json"; ok "reminders off, nothing fires mid-pitch (--with-reminders to keep them)"; fi

ARGS=()
if [[ "$MOCK" == 1 ]]; then ARGS+=(--mock); else [[ -n "$PHONE" ]] && ARGS+=(--phone "$PHONE"); fi
[[ "$NOOAK" == 1 || "$MOCK" == 1 && "$IS_MAC" == 1 ]] && ARGS+=(--no-oak)
[[ "$MOCK" == 0 && ( "$STT" == "whisper" || "$STT" == "elevenlabs" ) ]] && ARGS+=(--listen)
echo "== starting: scripts/run_station.sh ${ARGS[*]}"
MICPORT="$(envval PHONE_MIC_PORT)"; MICPORT="${MICPORT:-8443}"
if [[ "$MOCK" == 0 && -n "$MYIP" ]]; then
  echo
  echo "  >>> PHONE: open  https://$MYIP:$MICPORT/  in Chrome on the phone, tap Start microphone <<<"
  [[ "$OUT" == phone ]] && echo "      The station's voice comes out of that page too: media volume up; if it says 'Tap anywhere to turn on the sound', tap once."
  [[ "$(envval MIC_BACKEND)" != phone ]] && echo "      (MIC_BACKEND is not 'phone': set MIC_BACKEND=phone in .env, or start with scripts/test_jetson.sh)"
  echo
fi
exec scripts/run_station.sh ${ARGS[@]+"${ARGS[@]}"}
