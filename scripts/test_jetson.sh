#!/usr/bin/env bash
# Run the whole Jetson test from the Mac in one command. It FINDS the Jetson by itself (no IP needed), pushes your
# commits, pulls on the Jetson and runs scripts/demo.sh there (checks every part, then starts the station).
#
#   scripts/test_jetson.sh                                              # find the Jetson AND the phone relay, check, start
#   scripts/test_jetson.sh --phone ws://192.168.43.1:8765/ws           # same, but use this phone address
#   scripts/test_jetson.sh --check                                      # checks only, starts nothing
#   scripts/test_jetson.sh --mock                                       # rehearsal with fake parts
#   scripts/test_jetson.sh --sync-only                                  # only update the code on the Jetson, start nothing
#   scripts/test_jetson.sh --env INTENT_BACKEND=fuzzy --env STT_DEVICE=cuda ...   # set values in the Jetson's .env first
#   scripts/test_jetson.sh --probe                                      # update the code, report what the Jetson's GPU can do
#   scripts/test_jetson.sh --no-phone-mic ...                           # no phone page: station mic and speaker (default: the phone hears AND speaks)
#   scripts/test_jetson.sh --whisper ...                                # opt into local Whisper instead of ElevenLabs
#   scripts/test_jetson.sh --host emirhan@10.1.2.3 --check       # skip the search, use this address
#
# Everything that is not --host goes to scripts/demo.sh on the Jetson (--phone, --check, --mock, --yes ...). A station
# still running from the last time is stopped first. Env: JETSON_USER (default emirhan), JETSON_DIR (default
# kaira-ignite, relative to the Jetson's home). The last good address is cached in ~/.kaira-jetson (only used while
# the Mac is still on the same /24; names like ubuntu-emirhan.local are tried first).
set -uo pipefail
cd "$(dirname "$0")/.."

USER_J="${JETSON_USER:-emirhan}"; DIR="${JETSON_DIR:-kaira-ignite}"; CACHE="$HOME/.kaira-jetson"
TARGET=""; ARGS=(); WHISPER=0; PHONEMIC=1; SYNCONLY=0; PROBE=0; ENVSETS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) TARGET="$2"; shift 2 ;;
    --whisper) WHISPER=1; shift ;;
    --no-whisper) WHISPER=0; shift ;;
    --phone-mic) PHONEMIC=1; shift ;;   # the default, kept so old commands still work
    --no-phone-mic) PHONEMIC=0; shift ;;
    --sync-only) SYNCONLY=1; shift ;;
    --probe) PROBE=1; SYNCONLY=1; shift ;;
    --env) [[ "$2" =~ ^[A-Z][A-Z0-9_]*=[A-Za-z0-9_.,:/@+%=-]*$ ]] || { echo "--env wants NAME=value (only letters, digits and _ . , : / @ + % = -), got: $2"; exit 2; }
           ENVSETS+=("$2"); shift 2 ;;
    -h|--help) sed -n 2,19p "$0"; exit 0 ;;
    *) ARGS+=("$1"); shift ;;
  esac
done
[[ "$TARGET" == *"<"* || "$TARGET" == *">"* ]] && { echo "Write the address without < >, e.g. emirhan@10.1.2.3"; exit 2; }
[[ -n "$TARGET" && "$TARGET" != *@* ]] && TARGET="$USER_J@$TARGET"

# One ssh connection is reused, so the password is asked once.
SOCK="/tmp/kaira-ssh-%C"
# Host keys are not remembered: on a new hotspot an address is often reused by another device, and a stale entry would
# stop the login ("host identification has changed"). This is a demo network, not a place for secrets.
SSH=(ssh -o ConnectTimeout=6 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ControlMaster=auto -o ControlPath="$SOCK" -o ControlPersist=300)
trap '"${SSH[@]}" -O exit x >/dev/null 2>&1 || true' EXIT

port22() { nc -z -G 1 "$1" 22 >/dev/null 2>&1; }   # is something answering ssh there?

echo "== 1. Mac: is everything pushed?"
git fetch -q || echo "  (could not reach GitHub, going on)"
AHEAD="$(git rev-list --count '@{u}..HEAD' 2>/dev/null || echo 0)"
if [[ "$AHEAD" != 0 ]]; then
  echo "  $AHEAD commit(s) not pushed, the Jetson would not get them:"
  git log '@{u}..HEAD' --format='    %h %s'
  read -r -p "  Push to origin now? [y/N] " A
  [[ "$A" == [yY]* ]] && git push || echo "  not pushed, going on with what GitHub has"
else
  echo "  nothing to push"
fi

echo "== 2. Finding the Jetson"
MYIP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
if [[ -z "$TARGET" ]]; then
  # Names first (they follow the Jetson to a new network), then the cached address (only if it is in this Mac's
  # /24, otherwise it is from another network and stale), then the USB-C link. All asked in parallel, best first.
  CANDS=()
  for n in ubuntu-emirhan ubuntu kaira jetson nano orin ubuntu-desktop; do CANDS+=("$n.local"); done
  if [[ -f "$CACHE" ]]; then
    C0="$(cat "$CACHE")"; C0="${C0#*@}"
    if [[ "$C0" == *.local || -z "$MYIP" || "${C0%.*}" == "${MYIP%.*}" ]]; then CANDS+=("$C0"); else echo "  (cached address $C0 is from another network, ignored)"; fi
  fi
  CANDS+=("192.168.55.1")
  TMPD="$(mktemp -d)"
  for i in "${!CANDS[@]}"; do ( port22 "${CANDS[$i]}" && : > "$TMPD/$(printf %02d "$i")" ) & done
  wait
  FIRST="$(ls "$TMPD" 2>/dev/null | head -1)"; rm -rf "$TMPD"
  if [[ -n "$FIRST" ]]; then
    h="${CANDS[$((10#$FIRST))]}"; TARGET="$USER_J@$h"; echo "  found by name/address: $h"
  fi
fi
if [[ -z "$TARGET" ]]; then
  if [[ -z "$MYIP" ]]; then echo "  this Mac has no Wi-Fi address: join the same network as the Jetson (or plug in the USB-C cable) and run again"; exit 1; fi
  NET="${MYIP%.*}"
  echo "  scanning $NET.0/24 for devices that accept ssh (about 5 s) ..."
  TMP="$(mktemp)"
  for i in $(seq 1 254); do ( [[ "$NET.$i" != "$MYIP" ]] && port22 "$NET.$i" && echo "$NET.$i" >> "$TMP" ) & done
  wait
  FOUND=(); while IFS= read -r l; do FOUND+=("$l"); done < <(sort -t. -k4 -n "$TMP"); rm -f "$TMP"
  if [[ ${#FOUND[@]} -eq 0 ]]; then
    echo "  no device with ssh on $NET.0/24. Is the Jetson on this network and booted? A guest or university Wi-Fi often blocks"
    echo "  devices from seeing each other: use the phone hotspot for both, or the USB-C cable (192.168.55.1)."
    exit 1
  elif [[ ${#FOUND[@]} -eq 1 ]]; then
    TARGET="$USER_J@${FOUND[0]}"; echo "  one candidate: ${FOUND[0]}"
  else
    echo "  several devices accept ssh:"
    for i in "${!FOUND[@]}"; do
      N="$(dscacheutil -q host -a ip_address "${FOUND[$i]}" 2>/dev/null | awk '/^name:/{print $2; exit}')"
      echo "    $((i+1))) ${FOUND[$i]}  ${N:+($N)}"
    done
    read -r -p "  Which one is the Jetson? [1] " C; C="${C:-1}"
    [[ "$C" =~ ^[0-9]+$ && "$C" -ge 1 && "$C" -le ${#FOUND[@]} ]] || { echo "  not a valid choice"; exit 1; }
    TARGET="$USER_J@${FOUND[$((C-1))]}"
  fi
fi

echo "== 3. Logging in to $TARGET (password once, then it is reused)"
if ! "${SSH[@]}" "$TARGET" "test -d ~/$DIR" ; then
  echo "  login failed, or ~/$DIR is not there (set JETSON_DIR), or this is not the Jetson. Details above."
  echo "  Another user name? JETSON_USER=name scripts/test_jetson.sh ...    Known address? --host user@address"
  exit 1
fi
echo "$TARGET" > "$CACHE"

echo "== 4. Jetson: get the code"
# The Jetson has no GitHub login (HTTPS needs a token), so a failed pull falls back to copying the tracked files
# from this Mac. Untracked files (.env, .venv, models/, data/) are never touched. This also sends unpushed edits.
REV="$(git rev-parse HEAD)"
if PULL="$("${SSH[@]}" "$TARGET" "cd ~/$DIR && GIT_TERMINAL_PROMPT=0 git pull --rebase -q && test \"\$(git rev-parse HEAD)\" = '$REV'" 2>&1)" &&
   [[ -z "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "  git pull ok"
else
  WHY="$(echo "$PULL" | grep -E "^(error|fatal|remote):" | head -1 | cut -c1-90)"
  echo "  git pull did not work on the Jetson (${WHY:-the checkouts differ}), copying the files from this Mac instead"
  if git ls-files -z | rsync -rlpt --from0 --files-from=- --exclude='hardware/' -e "ssh -o ControlPath=$SOCK -o UserKnownHostsFile=/dev/null -o StrictHostKeyChecking=no -o LogLevel=ERROR" ./ "$TARGET:$DIR/"; then
    echo "  files copied ($(git rev-parse --short HEAD) + local edits)"
  else
    echo "  copy failed, stopping before launch"
    exit 1
  fi
fi

if [[ ${#ENVSETS[@]} -gt 0 ]]; then
  echo "== 4c. Jetson: settings in .env: ${ENVSETS[*]}"
  "${SSH[@]}" "$TARGET" "cd ~/$DIR && [ -f .env ] || cp .env.example .env; for kv in ${ENVSETS[*]}; do k=\${kv%%=*}; grep -v \"^\$k=\" .env > .env.tmp; echo \"\$kv\" >> .env.tmp; mv .env.tmp .env; done; echo '  done'"
fi
if [[ "$PROBE" == 1 ]]; then
  echo "== 5. Jetson: what can the GPU do?"
  "${SSH[@]}" -t "$TARGET" "cd ~/$DIR && .venv/bin/python scripts/jetson_gpu_probe.py"
  exit 0
fi
if [[ "$SYNCONLY" == 1 ]]; then
  echo "== done: the Jetson has the code of $(git rev-parse --short HEAD) (restart the station to see UI changes: scripts/test_jetson.sh ...)"
  exit 0
fi

PROFILE=(STT_BACKEND=elevenlabs TTS_BACKEND=elevenlabs LLM_BACKEND=elevenlabs AUDIO_OUTPUT=phone ELEVENLABS_STT_KEYTERMS=Jonathan)
VISION_ID="${ELEVENLABS_VISION_AGENT_ID:-$(sed -n 's/^ELEVENLABS_VISION_AGENT_ID=//p' .env 2>/dev/null | tail -1)}"
if [[ "$VISION_ID" =~ ^agent_[a-zA-Z0-9]+$ ]]; then
  PROFILE+=(ELEVENLABS_VISION_AGENT_ID="$VISION_ID")
fi
if [[ "$WHISPER" == 1 ]]; then
  echo "== 4b. Jetson: check the offline Whisper model"
  "${SSH[@]}" "$TARGET" "cd ~/$DIR && { ls models/whisper/* >/dev/null 2>&1 || bash scripts/download_whisper.sh; }" || exit 1
  PROFILE[0]=STT_BACKEND=whisper
fi
if [[ "$PHONEMIC" == 1 ]]; then PROFILE+=(MIC_BACKEND=phone)
else PROFILE[3]=AUDIO_OUTPUT=speaker; fi   # no phone page: the voice needs the station speaker again
# The hub lets real environment variables beat .env (python-dotenv override=False), so a profile value here would
# silently win over a value set with --env. A value the user set explicitly with --env stays out of the profile.
if [[ ${#ENVSETS[@]} -gt 0 ]]; then
  KEEP=()
  for kv in "${PROFILE[@]}"; do
    skip=0; for e in "${ENVSETS[@]}"; do [[ "${e%%=*}" == "${kv%%=*}" ]] && skip=1; done
    [[ "$skip" == 0 ]] && KEEP+=("$kv")
  done
  PROFILE=(${KEEP[@]+"${KEEP[@]}"})
fi

echo "== 5. Jetson: check and start (Ctrl+C stops everything)"
# Allocate a terminal so demo.sh can ask and show its log.
DEMO_ARGS=""
[[ ${#ARGS[@]} -gt 0 ]] && printf -v DEMO_ARGS ' %q' "${ARGS[@]}"
"${SSH[@]}" -t "$TARGET" "cd ~/$DIR && ${PROFILE[*]} scripts/demo.sh$DEMO_ARGS"
