#!/usr/bin/env bash
# Run the whole Jetson test from the Mac in one command. It FINDS the Jetson by itself (no IP needed), pushes your
# commits, pulls on the Jetson and runs scripts/demo.sh there (checks every part, then starts the station).
#
#   scripts/test_jetson.sh --phone ws://192.168.43.1:8765/ws           # find the Jetson, check, start
#   scripts/test_jetson.sh --check --phone ws://192.168.43.1:8765/ws   # checks only, starts nothing
#   scripts/test_jetson.sh --mock                                       # rehearsal with fake parts
#   scripts/test_jetson.sh --sync-only                                  # only update the code on the Jetson, start nothing
#   scripts/test_jetson.sh --env INTENT_BACKEND=fuzzy --env STT_DEVICE=cuda ...   # set values in the Jetson's .env first
#   scripts/test_jetson.sh --probe                                      # update the code, report what the Jetson's GPU can do
#   scripts/test_jetson.sh --phone-mic ...                              # use the phone's microphone (sets MIC_BACKEND=phone)
#   scripts/test_jetson.sh --no-whisper ...                             # do not set up speech recognition
#   scripts/test_jetson.sh --host emirhan@10.1.2.3 --check       # skip the search, use this address
#
# Everything that is not --host goes to scripts/demo.sh on the Jetson. Env: JETSON_USER (default emirhan),
# JETSON_DIR (default kaira-ignite, relative to the Jetson's home). The last good address is cached in ~/.kaira-jetson.
set -uo pipefail
cd "$(dirname "$0")/.."

USER_J="${JETSON_USER:-emirhan}"; DIR="${JETSON_DIR:-kaira-ignite}"; CACHE="$HOME/.kaira-jetson"
TARGET=""; ARGS=(); NOWHISPER=0; PHONEMIC=0; SYNCONLY=0; PROBE=0; ENVSETS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) TARGET="$2"; shift 2 ;;
    --no-whisper) NOWHISPER=1; shift ;;
    --phone-mic) PHONEMIC=1; shift ;;
    --sync-only) SYNCONLY=1; shift ;;
    --probe) PROBE=1; SYNCONLY=1; shift ;;
    --env) [[ "$2" =~ ^[A-Z][A-Z0-9_]*=[^[:space:]\'\"\$\`\;\&\|]*$ ]] || { echo "--env wants NAME=value (no spaces or quotes), got: $2"; exit 2; }
           ENVSETS+=("$2"); shift 2 ;;
    -h|--help) sed -n 2,11p "$0"; exit 0 ;;
    *) ARGS+=("$1"); shift ;;
  esac
done
[[ "$TARGET" == *"<"* || "$TARGET" == *">"* ]] && { echo "Write the address without < >, e.g. emirhan@10.1.2.3"; exit 2; }
[[ -n "$TARGET" && "$TARGET" != *@* ]] && TARGET="$USER_J@$TARGET"

# One ssh connection is reused, so the password is asked once.
SOCK="/tmp/kaira-ssh-%C"
SSH=(ssh -o ConnectTimeout=6 -o StrictHostKeyChecking=accept-new -o ControlMaster=auto -o ControlPath="$SOCK" -o ControlPersist=300)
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
if [[ -z "$TARGET" ]]; then
  CANDS=()
  [[ -f "$CACHE" ]] && CANDS+=("$(cat "$CACHE")")
  CANDS+=("192.168.55.1")                                             # USB-C link
  for n in ubuntu-emirhan ubuntu kaira jetson nano orin ubuntu-desktop "${USER_J#ubuntu_}"; do CANDS+=("$n.local"); done
  for h in "${CANDS[@]}"; do
    h="${h#*@}"
    if port22 "$h"; then TARGET="$USER_J@$h"; echo "  found by name/address: $h"; break; fi
  done
fi
if [[ -z "$TARGET" ]]; then
  MYIP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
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
if PULL="$("${SSH[@]}" "$TARGET" "cd ~/$DIR && GIT_TERMINAL_PROMPT=0 git pull --rebase -q" 2>&1)"; then
  echo "  git pull ok"
else
  WHY="$(echo "$PULL" | grep -E "^(error|fatal|remote):" | head -1 | cut -c1-90)"
  echo "  git pull did not work on the Jetson (${WHY:-no reason given}; usually no GitHub login or files copied earlier), copying the files from this Mac instead"
  if git ls-files -z | rsync -rlpt --from0 --files-from=- --exclude='hardware/' -e "ssh -o ControlPath=$SOCK" ./ "$TARGET:$DIR/" 2>&1 | tail -5; then
    echo "  files copied ($(git rev-parse --short HEAD) + local edits)"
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

if [[ "$NOWHISPER" == 0 ]]; then
  echo "== 4b. Jetson: speech recognition (Whisper) so the station hears \"Kaira, ...\""
  "${SSH[@]}" "$TARGET" "cd ~/$DIR && PHONEMIC=$PHONEMIC bash -s" <<'REMOTE'
set -u
[ -f .env ] || cp .env.example .env
if ! ls models/whisper/* >/dev/null 2>&1; then
  echo "  downloading the Whisper model (first time only, needs internet, a few minutes) ..."
  bash scripts/download_whisper.sh 2>&1 | tail -3
fi
if ls models/whisper/* >/dev/null 2>&1; then
  if grep -q '^STT_BACKEND=' .env; then sed 's/^STT_BACKEND=.*/STT_BACKEND=whisper/' .env > .env.tmp && mv .env.tmp .env; else echo 'STT_BACKEND=whisper' >> .env; fi
  echo "  STT_BACKEND=whisper set in .env, model present"
else
  echo "  Whisper model missing, speech stays off (check internet, or run scripts/download_whisper.sh on the Jetson)"
fi
if [ "${PHONEMIC:-0}" = 1 ]; then
  if grep -q '^MIC_BACKEND=' .env; then sed 's/^MIC_BACKEND=.*/MIC_BACKEND=phone/' .env > .env.tmp && mv .env.tmp .env; else echo 'MIC_BACKEND=phone' >> .env; fi
  echo "  MIC_BACKEND=phone set in .env"
fi
REMOTE
fi

echo "== 5. Jetson: check and start (Ctrl+C stops the station)"
# -t: a real terminal, so demo.sh can ask and show its log
"${SSH[@]}" -t "$TARGET" "cd ~/$DIR && scripts/demo.sh ${ARGS[*]:-}"
