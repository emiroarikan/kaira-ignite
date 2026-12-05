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
- **Status:** superseded by D-007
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
- **Status:** accepted
- **Decision:** Voice output goes through the Hama E80 speaker on the base station. Playing audio inside the OpenEarable is a stretch goal.
- **Why:** The OpenEarable's audio needs an Android phone with LE Audio, which we may not have.

## D-007: Voice is fully on-device; no ElevenLabs
- **Date:** 2026-12-04
- **Status:** accepted
- **Supersedes:** D-003
- **Decision:** We have no ElevenLabs API key, so the cloud backend is dropped. Text to speech runs on the Jetson behind the same `TTS` interface (`docs/INTERFACES.md`) with these backends:
  1. `piper`: default, offline neural TTS.
  2. `espeak`: robotic last-resort fallback that always works.
  3. `kokoro`: more natural voice, heavier. Try it only after the first slice works and only if the Jetson keeps up.
  4. `mock`: writes the text to the log, for development.

  Speech to text, when needed: local Whisper (`faster-whisper` or `whisper.cpp`), with a `mock` backend.
- **Why:** No key, unreliable venue Wi-Fi, lower latency, and a better privacy story for elderly users.
- **Consequence:** Spoken sentences come from fixed templates unless we decide on a local model or an API for wording (see open questions). Scene description needs a local model or plain detector labels read out by a template.

## D-008: Phone app is the middleman to the OpenEarable (first version)
- **Date:** 2026-12-04
- **Status:** proposed
- **Decision:** The OpenEarable connects to a phone running the OpenWearables app. The app's WebSocket connector exposes the earable to the Jetson over Wi-Fi (`ws://<phone-ip>:8765/ws`), read with the `open-wearables` Python client. Direct BLE from the Jetson is a later option.
- **Why:** The relay is documented and has an official Python client. Direct BLE has no ready client and depends on the Jetson's Bluetooth.
- **Consequence:** We need one phone, and a network both devices share (phone hotspot is the safe choice). `earable/` has a `phone_ws` backend (real), plus `mock`. Accept once T-02 and T-16 pass.

## D-009: Voice can play in the earphone through the phone relay
- **Date:** 2026-12-04
- **Status:** proposed
- **Decision:** Besides the station speaker (D-006), the hub can send synthesized speech to the earable with the WebSocket `store_sound` and `play_sound` calls. The station speaker stays as the fallback.
- **Why:** Speech in the ear suits visually impaired users better and needs no LE Audio phone. Limits on size and latency are unknown.
- **Consequence:** Accept after T-16 shows it works. Does not replace D-006 until then.

## D-010: Touchscreen UI is a local web page in a kiosk browser
- **Date:** 2026-12-04
- **Status:** proposed
- **Decision:** `ui/` serves one HTML page with `aiohttp`. The hub pushes `UiState` over a WebSocket and gets `UiAction` back. The Jetson shows the page in Chromium kiosk mode.
- **Why:** It can be built and checked in a Mac browser while the Jetson is not ready, it has no heavy dependencies, and large high-contrast text is easy to style.
- **Consequence:** Answers the open question on web page versus native app. Accept once the page runs on the Jetson screen (T-08).

## D-011: The station screen hangs off the Jetson with a DisplayPort to HDMI cable
- **Date:** 2026-12-05
- **Status:** accepted
- **Decision:** We buy a DisplayPort to HDMI cable and connect the Waveshare 7" directly to the Jetson's DisplayPort. No Raspberry Pi in between to drive the display.
- **Why:** The Jetson has no HDMI and no video over USB-C (T-01). A cable is one part with no software; a Pi as display middleman adds a second computer, its setup and a network hop.
- **Consequence:** Unblocks T-01 once the cable is in hand. If we want the speaker on the LCD's 3.5 mm output (`docs/setup-schematic.md`), the cable must carry audio; otherwise the Hama speaker needs a USB audio adapter.

## D-012: A small handheld or necklace companion screen
- **Date:** 2026-12-05
- **Status:** proposed
- **Decision:** Besides the station, the person carries a small "cute" companion: a handheld or necklace device with a screen (one that works with a Raspberry Pi) that shows the companion's face, alerts and possibly navigation arrows.
- **Why:** Something worn or held is closer to the person than the station, and suits a companion product better.
- **Open:** (1) Compute: the Raspberry Pi 5 was never picked up (README), so the device needs a Pi we can get, or a Pico 2 W with a small SPI screen (available from the desk). (2) Arrows conflict with D-004 (zone-level only, no turn-by-turn): RSSI gives near or far, not a direction. Arrows need a heading and a position, for example the earable IMU for the heading plus the camera for where the person is. Showing arrows needs a new entry that supersedes D-004. (3) It would be a new UI client of the hub, so it takes `UiState` over the same WebSocket (D-010).
- **Consequence:** Not started. Comes after the station demo works (AGENTS.md rule 13).

---

## Open questions

- Which LLM, if any, writes the spoken sentences and describes scenes? Options: fixed text templates (no model), a small local model on the Jetson, or a partner API if credits exist.
- Which phone do we use (Android or iOS), and how do the phone and Jetson share a network?
- How does the emergency "Call" button work (simulated alert, Android automation)? See `docs/hardware-scope.md` section 9.
- Is n8n part of the build or only a nice-to-have?
- Which model finds objects for "What's in front of me?" (T-19)? Options: YOLO on the OAK-D Lite (fixed labels, no Jetson load), an open-vocabulary detector on the Jetson (NanoOWL, YOLOE), or SAM 3 (needs Python 3.12, while JetPack 6 has 3.10, and is untested on the Orin Nano).
