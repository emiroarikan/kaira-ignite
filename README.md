# KAIRA: Personal Companion

KA:IGNITE hardware hackathon, KIT nova, Karlsruhe, 4-6 December 2026.
Track: **Personal Companion**.

Status and tasks: [PROGRESS.md](PROGRESS.md). Settled choices: [DECISIONS.md](DECISIONS.md).

## Team

- Emirhan Arıkan
- Bahadır Polat

## Idea

An assistive companion for elderly and visually impaired people. The person wears an earphone with sensors (OpenEarable). A base station in the room reads the signals and the camera, decides what is going on, and talks to the person. The station has a touchscreen with a small robot face.

What it does:

1. **Calming:** notices stress from the earphone's heart rate and speaks calmly, with a breathing exercise.
2. **Safety:** detects a fall with the camera (and the earphone's motion sensor), asks "Are you alright?", and alerts family if there is no answer.
3. **Awareness:** says what is around, finds things ("Where is my phone?") and guides the person to them, with a room map on the screen.

Demo story and script: [PROGRESS.md](PROGRESS.md).

## Architecture

```
 OpenEarable (worn): PPG, IMU, temperature
        |  BLE
        v
 Android phone (OpenWearables app, WebSocket relay, D-008), also the station's microphone (D-019)
        |  Wi-Fi hotspot: ws://<phone-ip>:8765/ws, audio over https://<station-ip>:8443/
        v
 Station (NVIDIA Jetson Orin Nano, D-002)
   hub: decisions (stress, fall, find, describe, reminders)
   vision: OAK-D Lite person and object detection with depth
   voice: ElevenLabs (cached) or Piper, Whisper for speech to text
   ui: touchscreen page in Chromium kiosk
        |
        v
 Station speaker (Hama E80). Speech stays out of the earphone (D-020).
```

The modules exchange only the messages in [docs/INTERFACES.md](docs/INTERFACES.md). Zone-level location from signal strength (D-004) is not built.

## Hardware

From the hackathon hardware desk (2026-12-04), to be returned complete. Parts and what they do: [docs/hardware-scope.md](docs/hardware-scope.md).

| Role | Item |
|---|---|
| Wearable | OpenEarable 2.0.1 kit (prototype, non-medical use only) |
| Compute | NVIDIA Jetson Orin Nano Developer Kit (P3766, 9-19 V) |
| Display | Waveshare 7" HDMI LCD (H), SKU 13857 |
| Camera | Luxonis OAK-D Lite; WowRobo 2 MP USB camera (unused backup) |
| Audio | Hama Stereo Speaker E80; DFRobot SEN0487 microphone (unused, the phone is the microphone) |
| Other | Boardoza BNO055 IMU (unused), 64 GB microSD, Sandberg 20000 PD65W powerbank, USB-C cable 3 m, breadboard and jumpers |

Not picked up: Raspberry Pi 5, Arduino UNO Q, Arduino Nano ESP32. Raspberry Pi Pico 2 W is available any time.

## Repository layout

```
README.md  AGENTS.md  CLAUDE.md  DECISIONS.md  PROGRESS.md   what, rules, choices, tasks and log
.env.example     config names (copy to .env, never commit .env)
docs/            INTERFACES.md (messages), RUNBOOK.md (connect and test), notes, archive/
hub/             orchestrator and decision logic
earable/         OpenEarable reader and signal processing
vision/          OAK-D camera, fall detection, scene
voice/           speech out (elevenlabs, piper, espeak, say, mock) and in (Whisper)
ui/              touchscreen page and server
scripts/         run_station.sh, setup_jetson.sh, prebake_voice.py, downloads
config/          reminders
tests/           pytest; fixtures/ holds a real 25 s earable recording
hardware/        enclosure scripts and notes (the duo box), slicing, depth scan
```

## Working together

Two people and several AI agents work in parallel: pull, read `PROGRESS.md` and `DECISIONS.md`, claim one task, work through the contracts in `docs/INTERFACES.md` (mock first), commit small, log in `PROGRESS.md`. All rules: [AGENTS.md](AGENTS.md).

## Getting started

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m hub --mock            # whole demo story with fake parts, no keys; open http://127.0.0.1:8080
python -m hub --mock --replay   # heart rate from a real earable recording
python -m hub --mock --phone ws://<phone-ip>:8765/ws   # real earphone (or EARABLE_WS_URL)
python -m hub --mock --oak      # real OAK-D camera; the view is at /camera
python -m hub.doctor            # pre-flight check (--deep boots the camera and times the voice)
python -m pytest
```

`python -m hub --help` lists every flag (`--mock` or `--live` is required). The live station, Jetson setup and the test table are in [docs/RUNBOOK.md](docs/RUNBOOK.md).

Debug keys on the screen (mock runs): 1 ok, 2 stress, 3 breathing, 4 fall (camera), 5 call, 6 guiding, 7 fall (IMU), 8 a person walks in or out, 9 move the cup and the phone, 0 next reminder, `[` `]` turn the head, b earphone button, t type a sentence as if spoken.
