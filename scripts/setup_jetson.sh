#!/usr/bin/env bash
# Set up (or update) the station software on the Jetson. Safe to run again. Needs internet once.
# Uses no sudo and changes nothing outside this folder; the few steps that need sudo are printed at the end
# (AGENTS.md rule 12: no firmware, no JetPack upgrade, no apt full-upgrade).
#
#   cd ~/kaira-ignite && git pull && bash scripts/setup_jetson.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Python venv"
[[ -d .venv ]] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt -r requirements-voice.txt

echo "== Piper voice"
VOICE="${PIPER_VOICE:-en_US-lessac-medium}"
[[ -f "models/piper/$VOICE.onnx" ]] || bash scripts/download_piper_voice.sh "$VOICE"
TTS_BACKEND=piper .venv/bin/python -m voice "Hello, it's lovely to see you." -o /tmp/kaira_hello.wav >/dev/null 2>&1 \
  && echo "piper ok: /tmp/kaira_hello.wav (play it: aplay /tmp/kaira_hello.wav)" || echo "!! piper did not run (see the error: run the command by hand)"

echo "== OAK camera model (downloads once, then cached; needs the camera plugged in)"
if .venv/bin/python -c "import depthai as d, sys; sys.exit(0 if d.Device.getAllAvailableDevices() else 1)"; then
  timeout 40 .venv/bin/python -m vision.oak || true
else
  echo "!! no OAK found: plug it in (and see the udev rule below), then run this script again"
fi

[[ -f .env ]] || { cp .env.example .env; echo "created .env from .env.example: set TTS_BACKEND=piper and EARABLE_WS_URL"; }

cat <<'EOF'

== Steps that need sudo (do them once, both of you agree first, AGENTS.md rule 12):
  # OAK camera access without root (Luxonis udev rule)
  echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="03e7", MODE="0666"' | sudo tee /etc/udev/rules.d/80-movidius.rules
  sudo udevadm control --reload-rules && sudo udevadm trigger      # then unplug and replug the OAK
  # robotic fallback voice (only if Piper fails)
  sudo apt install -y espeak-ng

== Then check everything:
  .venv/bin/python -m hub.doctor --deep --phone ws://<phone-ip>:8765/ws
EOF
