# Bosphorus: Personal Companion (working title)

KA:IGNITE hardware hackathon, KIT nova, Karlsruhe, 4-6 December 2026.
Track: **Personal Companion**.

> Status: first draft. The idea, scope and hardware may still change. Anything marked **TBD** is not decided yet.

## Team

- Emirhan Arıkan
- Bahadır Polat

## Idea

An assistive companion for elderly and visually impaired people. The person wears an earphone with sensors (OpenEarable). A base station in the room reads the signals, decides what is going on, and talks to the person with a natural voice. The voice is generated on the station itself (on-device text to speech, no cloud account needed; see DECISIONS.md D-007).

Three possible behaviours. We may build only one or two of them:

1. **Calming:** detect stress from the earphone sensors (heart rate, skin temperature, motion) and respond with a calming voice message.
2. **Guidance:** estimate whether the person is near the base station or has left its zone (BLE signal strength) and call them back by voice. Zone-level only, no turn-by-turn directions (D-004).
3. **Safety and awareness:** detect falls with a camera and describe what the camera sees when the person asks.

## Planned architecture

```
 OpenEarable (worn)
   PPG, IMU, skin temp, mics
        |  BLE
        v
 Android phone (OpenWearables app, WebSocket relay, D-008)
        |  Wi-Fi, ws://<phone-ip>:8765/ws
        v
 Base station (NVIDIA Jetson Orin Nano, see D-002)
   - reads earphone signals
   - camera: fall detection / scene description
   - decision logic (stress, location, fall)
   - voice: on-device TTS (Piper by default, espeak as fallback);
     local Whisper for speech to text (later)
   - optional: LLM for wording / scene description (local or API, TBD)
        |
        v
 Audio out: Hama speaker at the station (earphone via LE Audio is a stretch)
```

Open technical questions:

- How do we get live data from the OpenEarable to the hub? Through the phone app's WebSocket connector (D-008); it works on a laptop since T-02. Direct BLE from the Jetson is a later option.
- Can we play audio into the earphone? Probably yes through the phone relay (`store_sound` / `play_sound`, D-009), no LE Audio needed. Fallback: a speaker at the station.
- BLE signal strength is noisy. We aim for zone-level location (near / far / which room), not exact distance.

## Hardware

Picked up from the hackathon hardware desk on 2026-12-04. Everything must be returned complete at the end of the event.

| Role | Item | Qty | Status |
|---|---|---|---|
| Wearable | OpenEarable 2.0.1 kit (demonstration/prototype, non-medical use only) | 1 | In hand |
| Hub / compute | NVIDIA Jetson Orin Nano Developer Kit (model P3766, input 9-19 V, 5 A max) | 1 | In hand |
| Display | Waveshare 7" HDMI LCD (H) with case, SKU 13857 | 1 | In hand |
| Camera | Luxonis DepthAI OAK-D Lite (A00483) | 1 | In hand |
| Camera | WowRobo-Camera-101, 2 MP USB camera module (SO-101 type) | 1 | In hand |
| Audio out | Hama Stereo Speaker E80 | 1 | In hand |
| Audio in | DFRobot SEN0487 silicon MEMS microphone | 1 | In hand |
| Motion sensor | Boardoza BNO055 IMU module | 1 | In hand |
| Storage | SanDisk Ultra 64 GB microSDXC (UHS-I, A1) | 1 | In hand |
| Power | Sandberg Travel Powerbank 20000 PD65W | 1 | In hand |
| Cable | StarTech USB-C to USB-C, USB 2.0, 3 m (USB2CC3M) | 1 | In hand |
| Prototyping | by.B breadboard and jumper wire set, 224 pcs (BYB-3-74S5230) | 1 | In hand |
| Wiring | Renkforce jumper cable 40-pin, 0.3 m, male-female | 1 | In hand |
| Wiring | Renkforce jumper cable 40-pin, 0.3 m, female-female | 1 | In hand |

Not in hand yet (reserved in the form, not confirmed at pickup): Raspberry Pi 5 8 GB kit, Arduino UNO Q kit, Arduino Nano ESP32.

Details on what each part can do, risks and the proposed scope: [docs/hardware-scope.md](docs/hardware-scope.md).

Optional, available any time from the desk (large stock): Raspberry Pi Pico 2 W / Pico 2 WH. Possible use: extra BLE nodes or small sensor nodes. Not required for the core demo.

## Repository layout

```
.
├── README.md         what the project is (this file)
├── AGENTS.md         rules for humans and AI agents: read first
├── CLAUDE.md         points Claude Code to AGENTS.md
├── DECISIONS.md      settled choices and open questions
├── PROGRESS.md       task board, demo script, blockers, session log
├── .env.example      config names (copy to .env, never commit .env)
├── docs/
│   └── INTERFACES.md messages between modules
├── hub/              orchestrator and decision logic (Jetson)
├── earable/          OpenEarable data collection and features
├── vision/           cameras, fall detection, scene description
├── voice/            TTS / STT backends (piper, espeak, mock; kokoro to try)
├── ui/               touchscreen interface
├── tests/            pytest smoke tests; fixtures/ holds a real 25 s earable recording
└── hardware/         enclosure models and wiring notes
```

## Working together

We build this with two people and several AI agents in parallel. The workflow:

1. Pull, then read `PROGRESS.md` and `DECISIONS.md`.
2. Claim one task on the board.
3. Work only through the contracts in `docs/INTERFACES.md`, mock first.
4. Commit small, then log what you did in `PROGRESS.md`.

All rules are in `AGENTS.md`.

## Getting started

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m hub --mock            # whole demo story, no hardware, no keys; open http://127.0.0.1:8080
python -m hub --mock --replay   # same, heart rate from a real earable recording
python -m hub --mock --phone ws://<phone-ip>:8765/ws   # real OpenEarable through the phone relay (or EARABLE_WS_URL)
python -m hub --mock --oak      # real OAK-D camera: the eyes follow you, describe and find use it; view at /camera
python -m hub.doctor            # pre-flight check of every part (add --deep to boot the camera and time the voice)
python -m pytest
```

On the screen, debug keys inject events: 1 ok, 2 stress, 4 fall (camera), 5 call, 7 fall (IMU), 8 a person walks in or out, 9 move the cup and the phone, 0 next reminder. Voice and the emergency call are still mocked (speech only appears in the log and on the screen); see `PROGRESS.md`.
