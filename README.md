# KAIRA: a personal companion for elderly and visually impaired people

Built at the KA:IGNITE hardware hackathon (KIT nova, Karlsruhe, 4-6 December 2026), Personal Companion track.

[![KAIRA demo video on YouTube](https://img.youtube.com/vi/Fog_js5hTiw/maxresdefault.jpg)](https://youtu.be/Fog_js5hTiw)

**Demo video:** https://youtu.be/Fog_js5hTiw

KAIRA is a small station for the living room, and the companion on its screen is called Jonathan. The person wears an OpenEarable 2.0 earphone that measures heart rate and head motion. A camera on the station sees the room. A Jetson Orin Nano combines both, decides what is going on, and talks to the person through their phone and a small robot face on a 7" touchscreen. It greets them, tells them how their heart is doing, says what is around them and where their phone is, talks them through a breathing exercise when they get stressed, and asks "Are you alright?" when they fall, then alerts a family member if nobody answers.

Status and tasks: [PROGRESS.md](PROGRESS.md). Settled choices: [DECISIONS.md](DECISIONS.md).

## What it does

| Beat | What happens |
|---|---|
| Greeting | The sleeping station sees the person arrive, wakes up, its eyes follow them, and it greets them by name. Their live heart rate shows in the corner. |
| Check-in | "Jonathan, how am I?" (or a tap): "Your heart is nice and steady, at 72 beats a minute." |
| Low vision help | "Jonathan, what's around me?" names the nearest things with direction and distance and draws a top-down room map. "Where is my phone?" answers from what the camera last saw and guides the person step by step until they are next to it. Visual questions the rules cannot answer ("what colour is this?") send one camera frame to a vision model. |
| Stress | A sustained heart rate rise above the person's own baseline makes the station speak calmly and breathe with them; the face breathes too. |
| Fall | The camera (body shape) or the earphone's motion sensor detects a fall. The station asks "Are you alright?", counts down, and if there is no answer it calls for help: an alert goes to a family member through an n8n webhook (Telegram in our workflow). The phone call itself is simulated. |

Medication reminders and free small talk ("Jonathan, tell me something nice") also work. The screen has a touch interface for everything the voice does.

## Architecture

```mermaid
flowchart LR
    E["OpenEarable 2.0<br/>PPG, IMU"] -->|BLE| P["Android phone<br/>OpenWearables app<br/>WebSocket relay"]
    P -->|"heart rate, motion<br/>ws :8765"| H
    P <-->|"microphone in, speech out<br/>https :8443"| H
    C["OAK-D Lite<br/>detection + stereo depth"] -->|USB| H
    subgraph J["Jetson Orin Nano (the station)"]
        H["hub<br/>state machine, safety rules,<br/>room model"]
        H --> UI["ui<br/>7 inch kiosk page"]
        H --> V["voice<br/>speech to the phone"]
    end
    V -->|"WAV over the mic page socket"| P
    H <-->|"speech text, chat,<br/>one camera frame"| EL["ElevenLabs cloud<br/>Scribe STT, Flash TTS,<br/>agent (Qwen), vision agent (Gemini)"]
    H -->|"help alert"| N["n8n webhook<br/>Telegram"]
    EL -.->|"offline: Whisper, Piper,<br/>cached sentences"| H
```

- **Earable**: the earphone streams raw PPG and IMU over Bluetooth to the OpenWearables app on an Android phone, which relays them over Wi-Fi (the phone's hotspot is the station's network). We compute heart rate, motion quality and fall candidates ourselves in `earable/`.
- **Microphone**: the phone is also the station's microphone. A page served by the station over HTTPS (`:8443`) streams the phone's mic to the Jetson (D-019).
- **Camera**: the OAK-D Lite runs person and object detection on its own chip and gives stereo depth. `vision/` turns that into presence, a scene snapshot, and camera falls. `/camera` on the station shows the detection view and the depth view.
- **Hub**: one asyncio event loop with a state machine (`hub/`). Stress, fall, calling for help and all numbers are plain rules. A room model keeps where things were last seen, and the radar and descriptions show only confident detections (D-026).
- **Voice**: ElevenLabs Scribe streams speech to text, ElevenLabs Flash speaks, and a scoped ElevenLabs agent running Qwen handles chat and rewords descriptions. A separate Gemini agent gets one camera frame for visual questions. Offline fallbacks: Whisper (speech to text), Piper (text to speech), and a cache of every sentence already spoken (`models/tts_cache/`), which `scripts/prebake_voice.py` fills ahead of time. Speech plays on the phone: the same page that sends the microphone plays each sentence (`AUDIO_OUTPUT=phone`, D-028). If the page is closed, the relay app plays it on the phone, then the station speaker.
- **Speech understanding**: rules first. Words the rules do not know can go through an optional intent router (`INTENT_BACKEND`, default `rules`, D-024). Safety words (help, stop, yes, no) are always handled by the rules alone.

Every box has a mock, so the whole story runs without hardware. The modules exchange only the messages in [docs/INTERFACES.md](docs/INTERFACES.md). Wiring and link budget: [docs/setup-schematic.md](docs/setup-schematic.md).

## Hardware

Borrowed from the hackathon hardware desk (4 Dec 2026) and returned complete. Parts and what they do: [docs/hardware-scope.md](docs/hardware-scope.md).

| Role | Item |
|---|---|
| Wearable | OpenEarable 2.0.1 kit (prototype, non-medical use only) |
| Compute | NVIDIA Jetson Orin Nano Developer Kit (P3766, 9-19 V) |
| Display | Waveshare 7" HDMI LCD (H), SKU 13857, 1024x600, touch over USB |
| Camera | Luxonis OAK-D Lite (a WowRobo 2 MP USB camera is unused backup) |
| Audio | The phone is the microphone and the loudspeaker (D-019, D-028); the Hama E80 speaker and a DFRobot SEN0487 mic are unused |
| Phone | An Android phone: earphone relay, hotspot, microphone, speaker |
| Other | Boardoza BNO055 IMU (unused), 64 GB microSD, Sandberg 20000 PD65W powerbank |

The enclosure is our own: two 3D-printed parts (shell and back cover), generated from a Python script. Notes and previews: [hardware/enclosure-duo.md](hardware/enclosure-duo.md).

## Run it

### On any Mac or Linux machine, no hardware, no keys

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m hub --mock            # open http://127.0.0.1:8080
python -m hub --mock --replay   # heart rate from a real earable recording
python -m pytest -q             # 465 passed, 1 skipped (as of 6 Dec)
```

`--mock` fakes every part that is not given for real. In the browser, debug keys play the story: `2` stress, `4` fall by camera, `7` fall by IMU, `5` call, `8` person arrives, `9` things move, `0` reminder, `t` type a sentence as if spoken. The full list is in [docs/RUNBOOK.md](docs/RUNBOOK.md). `python -m hub --help` lists every flag.

Real parts can be added one at a time: `--phone ws://<phone-ip>:8765/ws` (real earphone), `--oak` (real camera, view at `/camera`), `--listen` (microphone), `--voice elevenlabs|piper|espeak|say`. `python -m hub.doctor` checks what is ready (`--deep` also boots the camera and times the voice).

### The live station on the Jetson

From the Mac, with the Mac, the Jetson and the phone on the same network (the phone's hotspot), one command:

```bash
scripts/test_jetson.sh
```

It finds the Jetson (by name, then the last address if still on the same network, then a scan), asks for the ssh password once, copies the working tree to it, and starts `scripts/demo.sh` there. `demo.sh` stops a station left over from an earlier run, finds the phone relay on the network by itself, allows the phone's microphone page, checks the camera, screen and speaker, prebakes the voice, then starts `scripts/run_station.sh` (hub plus Chromium kiosk). Without an ElevenLabs key or internet it falls back to Whisper, Piper and fixed sentences. Just before the start it prints the address to open on the phone for the microphone (`https://<jetson-ip>:8443/`, tap Start microphone).

Useful options: `--phone ws://<ip>:8765/ws` (use this phone address), `--check` (only check), `--mock` (rehearse with fake parts), `--sync-only`, `--probe` (report what the Jetson's GPU can do), `--whisper` (offline speech to text), `--no-phone-mic`, `--env NAME=value` (set a value in the Jetson's `.env`), `--host user@address`.

First-time Jetson setup (`scripts/setup_jetson.sh`), the test table and troubleshooting: [docs/RUNBOOK.md](docs/RUNBOOK.md).

## Configuration

Copy `.env.example` to `.env`. It lists every variable with a comment; the important ones:

| Variable | Meaning |
|---|---|
| `TTS_BACKEND` | `elevenlabs` (cloud, cached, falls back to on-device), `piper`, `espeak`, `say` (Mac), `mock` |
| `STT_BACKEND` | `elevenlabs` (Scribe streaming), `whisper` (offline), `mock` |
| `LLM_BACKEND` | `elevenlabs` (scoped agent), `claude`, `templates` (nothing sent anywhere), `mock` |
| `ELEVENLABS_API_KEY` | Key for speech, recognition and agents. Secret, `.env` only |
| `ELEVENLABS_AGENT_ID` | The text agent used for chat and rewording (prompt: `SYSTEM` in `hub/llm.py`) |
| `ELEVENLABS_VISION_AGENT_ID` | Optional image-capable agent for visual questions. Empty: no camera frame ever leaves the station |
| `ELEVENLABS_VOICE_ID` | Optional voice choice |
| `MIC_BACKEND` | `phone` (the phone's browser page), `auto`, `sounddevice`, `arecord`, `none` |
| `AUDIO_OUTPUT` | Where speech plays: `phone` (the live demo: the phone mic page plays it, needs `MIC_BACKEND=phone`), `speaker` (default, the machine's own speaker), `earphone`, `both` |
| `AUDIO_DEVICE`, `AUDIO_PLAYER` | The station speaker, if one is used (`kaira` on our Jetson) |
| `EARABLE_WS_URL` | The phone relay, `ws://<phone-ip>:8765/ws` (the IP changes with each hotspot) |
| `INTENT_BACKEND` | `rules` (default), `fuzzy`, `gemma` (experimental) |
| `STT_DEVICE` | Whisper on `cpu` (default), `cuda` or `auto`; see [docs/gpu-speech.md](docs/gpu-speech.md) |
| `WORLD_SHOW_CONF` and related `WORLD_*` | Confidence thresholds for what the radar shows (D-026) |
| `N8N_WEBHOOK_URL` | Family alert. Empty: the call stays simulated |
| `PERSON_NAME`, `CONTACT_NAME`, `STATION_NAME` | Names used in greetings and the alert |
| `REMINDERS_FILE` | JSON list of reminders |

With no `.env` at all the hub still starts in `--mock`.

## Privacy and safety

- **What goes to the cloud (ElevenLabs), only when the cloud backends are on:** the microphone audio (speech to text), the sentences to speak, the text of what was said and recent dialogue with a short room summary (chat agent), and, only if `ELEVENLABS_VISION_AGENT_ID` is set and a visual question needs it, one JPEG from the camera. A family alert posts a short text to your own n8n webhook. Heart rate, motion and the continuous camera stream stay on the station.
- **Safety stays on the device.** Stress detection, fall detection, the fall countdown, "help" and "I can't breathe", the call, and every heart rate number are rules in `hub/`. The cloud model only rewords descriptions and answers small talk; if it fails or is slow, a fixed sentence is used. It cannot start or cancel an alert.
- **Works offline.** Fixed sentences are cached, Piper and Whisper are the fallback, and `python -m hub --mock` needs nothing.
- **Secrets** live in `.env`, which is gitignored. `.env.example` has names only.
- The earphone is a research prototype and this is not a medical device. The "call" is a message to a family member, not a phone call, and the screen says so.

## Repository layout

```
README.md  AGENTS.md  CLAUDE.md  DECISIONS.md  PROGRESS.md   what, rules, choices, tasks and log
.env.example     config names (copy to .env, never commit .env)
hub/             orchestrator: event loop, state machine, room model, language model client, doctor
earable/         OpenEarable reader (phone relay), signal processing, fall and heading
vision/          OAK-D camera, person and object detection, depth, fall detection
voice/           ElevenLabs, Piper, Whisper, phone microphone, playback
ui/              touchscreen page (robot face, radar) and its server
scripts/         test_jetson.sh, demo.sh, run_station.sh, setup_jetson.sh, prebake_voice.py, downloads
config/          reminders
docs/            INTERFACES.md, RUNBOOK.md, device notes, GPU speech, archive/ (history)
hardware/        enclosure scripts, notes and previews, depth scan
tests/           pytest; fixtures/ holds a real 25 s earable recording
```

## Team

- Emirhan Arıkan: hub, voice, UI, hardware and enclosure
- Bahadır Polat: earable (OpenEarable connection, signal processing, fall and heading)

Vision, the ElevenLabs pipeline and much of the code were written together with AI coding agents (Claude Code, Codex) under the rules in [AGENTS.md](AGENTS.md).

## Limits and what is not finished

- Stress thresholds are tuned on resting recordings only; a real stress rise (stairs, squats) has not been recorded. The IMU fall detector has never seen a real fall, and the camera fall detector needs thresholds checked on a real fall on a mat.
- Zone-level location from signal strength (D-004) is not built.
- The radar confidence thresholds (D-026) and the intent router (D-024) are untested on the real camera and in a loud room; `gemma` and the GPU speech build (D-025) were written but never run on the Jetson.
- The 10-minute load test of camera, voice and screen together (T-17) is not done. Offline Whisper on the Jetson CPU can take several seconds per phrase.
- The camera detects only the 80 COCO kinds (no keys, glasses or pill bottles); open-vocabulary find is an idea (T-35).
- The phone must keep the OpenWearables app and the microphone page in the foreground; a locked phone screen silences the microphone and the voice. The earphone stream drops now and then (T-21).
- The family alert is a webhook message. No real phone call is placed.
- Speech plays on the phone, not in the earphone: the Android phone has no LE Audio (D-020). The phone voice (D-028) was tested with Chrome on a Mac playing the phone's part, not yet on the real phone, and it needs the mic page in the foreground.
- The camera is fixed in the station, so it sees only the room it faces.
