# Decisions

Settled choices, newest at the bottom. To change one, add a new entry that says **Supersedes D-xxx**. Don't edit old entries except to set their status to `superseded`.

Status values: `proposed` (being discussed), `accepted`, `superseded`.

---

## D-001: Track and target users
- **Date:** 2026-12-04
- **Status:** accepted
- **Decision:** We compete in the Personal Companion track. Target users are elderly people, with visually impaired people as a second use case.
- **Why:** It fits the OpenEarable's sensors (heart rate, motion, temperature) and makes a clear demo story.

## D-002: The Jetson Orin Nano is the hub
- **Date:** 2026-12-04
- **Status:** accepted
- **Decision:** The base station runs on the NVIDIA Jetson Orin Nano Developer Kit with the Waveshare 7" HDMI touchscreen. A Raspberry Pi 5 is optional, not planned.
- **Why:** The Jetson is in hand. A Pi 5 was reserved but not picked up. The Jetson can also run camera models and local voice models.
- **Consequence:** Everything must install on aarch64 with the Jetson's Python.

## D-003: Voice runs locally by default; ElevenLabs is optional
- **Date:** 2026-12-04
- **Status:** accepted
- **Decision:** Text to speech sits behind one interface (`voice/`, see `docs/INTERFACES.md`) with swappable backends:
  1. `piper`: default, offline neural TTS on the Jetson.
  2. `elevenlabs`: used only if we get an API key from the partner.
  3. `espeak`: robotic last-resort fallback that always works.
  4. `mock`: writes the text to the log, for development.

  The backend is chosen with `TTS_BACKEND` in `.env`.
- **Why:** We may not get an ElevenLabs key. Venue Wi-Fi is unreliable. Local voice has lower latency and a better privacy story for elderly users.
- **Alternatives:** Kokoro (more natural voice, heavier, worth a try if the Jetson keeps up), Coqui XTTS (too heavy), a phone's built-in TTS.
- **Speech to text:** same pattern. Default is local Whisper (`faster-whisper` or `whisper.cpp`), with a `mock` backend. Not needed for the first slice.

## D-004: Location is zone-level, not distance in metres
- **Date:** 2026-12-04
- **Status:** accepted
- **Decision:** We estimate near / far / which zone from BLE signal strength (RSSI), optionally with the camera. We don't promise metric distance.
- **Why:** RSSI is too noisy indoors for metres.

## D-005: Modules talk through message contracts; mocks first
- **Date:** 2026-12-04
- **Status:** accepted
- **Decision:** `hub`, `earable`, `vision`, `voice` and `ui` exchange only the messages defined in `docs/INTERFACES.md`. For now they run in one process with `asyncio` queues. Every module has a mock backend.
- **Why:** Two people and several agents can work in parallel without breaking each other, and the demo still runs if a device fails.

## D-006: Audio plays on the station speaker first
- **Date:** 2026-12-04
- **Status:** proposed
- **Decision:** Voice output goes through the Hama E80 speaker on the base station. Playing audio inside the OpenEarable is a stretch goal.
- **Why:** The OpenEarable's audio needs an Android phone with LE Audio, which we may not have.

---

## Open questions

- Which LLM, if any, writes the spoken sentences and describes scenes? Options: fixed text templates (no model), a small local model on the Jetson, or a partner API if credits exist.
- How do we get live OpenEarable data? Direct BLE from the Jetson, or through the phone app?
- Is n8n part of the build or only a nice-to-have?
- Is the touchscreen UI a web page (kiosk browser) or a native app?
