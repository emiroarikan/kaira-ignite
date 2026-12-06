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
- **Status:** superseded by D-007. Full text: [docs/archive/decisions-superseded.md](docs/archive/decisions-superseded.md#d-003-voice-runs-locally-by-default-elevenlabs-is-optional)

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

## D-009: Voice can play in the earphone through the phone relay (superseded by D-020)
- **Status:** superseded by D-020. Full text: [docs/archive/decisions-superseded.md](docs/archive/decisions-superseded.md#d-009-voice-can-play-in-the-earphone-through-the-phone-relay-superseded-by-d-020)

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

## D-013: Companion-first UI on the 7" station screen
- **Date:** 2026-12-05
- **Status:** accepted
- **Decision:** Pivot the 7" touchscreen UI (`ui/static/index.html`, extending D-010) from a clinical vitals dashboard to an expressive personal companion:
  1. **Centerpiece companion face:** Replace the giant `hr_bpm` readout and sparkline hero with a warm, animated companion face (blinking eyes, subtle idle breathing, attentive/listening expression, calming expression during `breathing`, concerned look during `fall_alert`).
  2. **Subtle telemetry:** Move live heart rate (`hr_bpm`) and connection status into a small, unobtrusive corner pill (always visible so judges see real OpenEarable data, without making the screen look like a hospital monitor). Keep the existing `ok`, `stress`, `breathing`, `fall_alert`, `calling`, `guiding` (and optional `describe`) modes and high-contrast accessible typography.
  3. **Gaze / presence (when OAK-D runs):** Optionally feed normalized horizontal person position from the OAK-D detector so the companion's eyes subtly follow the person in the room.
  4. **Friendly interactive triggers:** Alongside `"I'm okay"` and `"Call for help"`, provide approachable companion actions (e.g., check-in / relax / `"What's in front of me?"` for T-19) so the user can initiate interaction rather than only reacting to alarms.
- **Why:** The current `96px` heart-rate readout + sparkline + `"No events yet"` layout reads like an Edge AI patient monitor, which hurts evaluation in the **Personal Companion** track. Putting the companion character on the 7" station screen delivers warmth immediately without waiting for secondary hardware (D-012 stays deferred until after the station demo works).
- **Consequence:** Reuses the existing `hub` <-> `ui` WebSocket architecture (D-010). Any new `UiState` fields (e.g., gaze `x`, face expression) or `UiAction` values must be added to `docs/INTERFACES.md` and `hub/messages.py` in the same commit (`AGENTS.md` rule 4). `python -m hub --mock` and `pytest` must continue passing.

## D-014: Proactive, warm companion voice and demo framing
- **Date:** 2026-12-05
- **Status:** accepted
- **Decision:** Shift spoken copy, interaction triggers, and hardware presentation from a passive alarm box to a warm, proactive companion:
  1. **Conversational copy (`hub/brain.py`, `ui/server.py`):** Replace clinical/system strings (`"All good"`, `"I notice your heart is beating fast..."`) with warm, personal companion phrasing and a calm, reassuring tone.
  2. **Proactive presence moments:** Add non-emergency companion beats—e.g., greeting the person when the OAK-D detects arrival after absence, and user-initiated check-ins or breathing sessions—while keeping fall and stress rules deterministic and fast (`hub/brain.py`).
  3. **In-ear intimacy (D-009 / T-16):** Prioritize testing speech inside the OpenEarable via `store_sound` / `play_sound` as a signature companion experience (with the station speaker D-006 as default/fallback).
  4. **Skip unnecessary hardware complexity:** Keep the 2 MP WowRobo USB camera as an unused backup (OAK-D Lite handles vision on-device), skip <1B LLM tool-calling unless everything else is finished (use deterministic rules/templates first), and angle the `T-10` desk enclosure like a friendly smart-display buddy that hides the Jetson board and wiring.
- **Why:** Judges evaluate the Personal Companion track on human warmth, everyday usefulness, and emotional connection—not just raw sensor/edge-AI pipelines. We keep all existing engineering (`earable/`, `hub/`, `OAK-D`, `piper`) and reframe the experience around human moments.
- **Consequence:** `T-26` tracks implementing the UI + warm-copy/presence updates; `T-10` enclosure styling follows the desk-companion form factor.

## D-015: ElevenLabs voice, cached, with the on-device voice as the safety net
- **Date:** 2026-12-05
- **Status:** proposed (both humans agree first)
- **Amends:** D-007 (we now have an ElevenLabs key)
- **Decision:** `--voice elevenlabs` speaks through ElevenLabs. Every sentence is cached on disk once said, the fixed sentences are pre-rendered before the demo (`scripts/prebake_voice.py`), and when the API fails or is slow the sentence is spoken by the on-device voice (Piper on the Jetson). Speech input stays on-device (Whisper).
- **Why:** a warmer voice matters for the Personal Companion judging; the cache and the fallback keep D-007's reasons (venue Wi-Fi, latency, privacy) for everything safety-related.
- **Consequence:** `ELEVENLABS_API_KEY` in `.env` only. Sentences with live numbers (heart rate, distances) go to the cloud when online, otherwise Piper.

## D-016: Family alerts go through an n8n webhook
- **Date:** 2026-12-05
- **Status:** proposed (both humans agree first)
- **Decision:** a `CallRequest` (fall with no answer, call button, "help" then "yes") is posted as JSON to `N8N_WEBHOOK_URL`; the n8n workflow sends it to the family (Telegram first, `docs/n8n-alert-workflow.json`). Cancelling sends an all-clear. Without the URL the call stays simulated and the screen says so.
- **Why:** closes T-18 with a real message instead of a fake call, and the channel (Telegram, WhatsApp, SMS) can change in n8n without touching the station.
- **Consequence:** needs internet at the moment of the alert; three retries, and the screen says honestly when nobody could be reached.

## D-017: The companion is a small cute robot, drawn in HTML/CSS (no React or WebGL on the station)
- **Date:** 2026-12-05
- **Status:** accepted (Emirhan, 2026-12-05)
- **Extends:** D-013 (companion face), D-010 (UI is one local web page)
- **Decision:** The face becomes a small robot instead of a human cartoon: warm shell, dark glass visor, two glowing capsule eyes, ear pods with antennas. No pupils, brows or tongue. Feelings show through lids that change the eye shape, the antennas and whole-body motion: happy domes, closed arcs when calm, a worried slant, heart eyes on touch. The look comes from a requested React Three Fiber "robot-hero" component, but it is ported to the existing page, not installed.
- **Why:** Research on older users is mixed. In still-image studies they lean towards human faces, but the uncanny valley gets deeper with motion, and ElliQ (built for older adults) avoids a face on purpose so it feels neither childish nor creepy. Screen-eye robots (Vector, EMO) stay readable and cute with eye shape alone. The React component would need Node, React, three.js, Tailwind and shadcn on the Jetson. It loads its `Environment preset="studio"` HDR from a CDN at runtime, which fails offline at the venue. It renders WebGL shadows next to the OAK-D and Piper (T-17), and it is a shop landing page (nav, "Buy Now", mouse following) rather than a touch kiosk.
- **Consequence:** Still only transform and opacity animate. `prefers-reduced-motion` stops the antenna wobble and the tip glow too. The `love` expression is local to the page and is not part of `UiState`. If we later want a web landing page for the pitch, it goes in a separate Next.js + shadcn app outside the station, where the component can be used as is.

## D-018: A scoped cloud language model rewords two kinds of answers; everything else stays templates
- **Date:** 2026-12-05
- **Status:** accepted (Emirhan, 2026-12-05; Bahadır wrote it)
- **Answers:** the open question "Which LLM, if any, writes the spoken sentences"; replaces the LLM part of D-014 item 4
- **Decision:** `LLM_BACKEND=claude` sends two kinds of requests to Claude Haiku 5.5 (`claude-haiku-5-5`, effort low) through the Messages API: the describe answer, reworded warmly with the facts kept, and speech the rules do not understand (small talk). Help, falls, calls, find directions, reminders and heart-rate numbers never go to the model. Every request carries the template as its fallback, said when the model is off, slower than 1.5 s or fails. Default `templates`: nothing is sent anywhere. Standard library HTTPS (like `voice/cloud.py`), so no new package on the Jetson.
- **Why:** ElevenLabs makes the voice sound human, but the words were fixed templates: the same sentence every time, and "Sorry, I didn't catch that" for anything outside about 12 intents. A local model on the Orin Nano would compete with Whisper, Piper and Chromium for the 8 GB and add seconds; a small cloud model answers in well under a second and the template covers every failure.
- **Amendment (no Anthropic key):** `LLM_BACKEND=elevenlabs` does the same through an ElevenLabs agent (text conversation API, alpha): create the agent in the ElevenLabs dashboard, paste `SYSTEM` from `hub/llm.py` as its system prompt, pick a Claude model, turn off its first message and tools, and set `ELEVENLABS_AGENT_ID`. It uses the existing `ELEVENLABS_API_KEY`, billed from ElevenLabs credits. A fresh conversation per answer, prepared in advance. Latency is not documented: measure with `hub.doctor --deep`.
- **Consequence:** `LLM_API_KEY` in `.env` only (backend claude). What the person says outside the safety intents, and what the camera sees, leaves the station when the model is on (say so in the pitch). Describe answers start with a prebaked "Let me have a look." so the wait is not silent. Not yet measured on venue Wi-Fi.

## D-019: The station hears through the phone's microphone (browser page, WebSocket), not the SEN0487
- **Date:** 2026-12-05
- **Status:** accepted (Emirhan)
- **Extends:** D-008 (the phone is already in the demo and on the station's network)
- **Decision:** `MIC_BACKEND=phone`. The station serves a small page at `https://<station-ip>:8443/`. The phone opens it, taps "Start microphone", and the browser streams 16 kHz mono audio over a WebSocket (`voice/phonemic.py`). From there it is an ordinary `MicSource`, so mute while the station speaks, barge-in and Whisper are unchanged. The SEN0487 and the USB/arecord backends stay as options.
- **Why:** the earphone's own microphone cannot stream through the phone app (it records to SD only), the SEN0487's wiring is still open (T-01), and the phone is in the demo anyway. A web page needs no app and no new package (aiohttp and numpy are already in).
- **Consequence:** one tap the first time; after that the page starts by itself whenever it is opened (home-screen shortcut), and the station accepts audio only from the phone the earphone relay uses (`--phone` URL; `PHONE_MIC_ALLOW` adds more). A fully hands-off start needs a native app on the phone, which we do not build. The page must stay open with the screen on (it asks for a wake lock); a phone in the pocket with a locked screen stops sending. The browser only allows the microphone on HTTPS, so the station makes a self-signed certificate (`openssl`, `models/phone_mic/`) and the phone shows a warning once: Advanced, Proceed. The audio travels over the local network unencrypted by anything but that certificate and goes nowhere else. The phone's echo cancellation and noise suppression are on. Adds the phone-to-station delay (tens of ms) to the reply time.

## D-020: Speech comes out of the station speaker, not the earphone
- **Date:** 2026-12-05
- **Status:** accepted (Emirhan)
- **Supersedes:** D-009 (voice in the earphone)
- **Decision:** `AUDIO_OUTPUT=speaker` (the default). The station speaks through the Hama speaker. The earphone only senses (heart rate, motion).
- **Why:** the app plays `play_sound` on the phone's media output, so it reaches the earphone only if the phone sends media audio to it over Bluetooth. Our Android phone does not support LE Audio, which the OpenEarable needs for that.
- **Consequence:** T-16 is closed without the earphone speech test. `voice/earphone.py` and `AUDIO_OUTPUT=earphone|both` stay in the code, off by default and untested on a real earphone. The phone's microphone (D-019) and the station speaker are now the whole audio path. The earphone button (T-33) is unaffected. The pitch says the station speaks, not the ear.

## D-021: Station screen look: black glass, light type, a dark glass robot with glowing gradient eyes
- **Date:** 2026-12-05
- **Status:** accepted (Emirhan)
- **Extends:** D-017 (the robot), D-013 (companion-first screen)
- **Decision:** the screen is pure black with light Inter type (weights 200 to 500) and plain white text buttons, in the manner of a HomePod. The only colour is in the robot and in what it points at. The robot is a dark glass head with two glowing capsule eyes (violet, pink and amber), two ear pods and two antennas with light dots. It has no cream shell, mouth, cheeks or sparkles. Speaking shows as a thin bar of light under the eyes. The mood changes the eye and dot colours: cool blue for breathing, amber for stress, coral for a fall or a call. A fall shows the countdown inside the head and no longer flashes the screen red. The only filled button is "I'm okay"; "Hold to call" is a quiet outlined circle.
- **Why:** the first version looked generated (cream shell, pastel tiles, coloured background per mode). One accent on black reads calmer, looks closer to a real product, and keeps the text large and high contrast for people with low vision.
- **Consequence:** only `ui/static/index.html` changed, plus a bundled font file (`ui/static/fonts/Inter-latin-variable.woff2`, 48 KB, SIL Open Font License) so the screen needs no internet. No contract change: the same `UiState`, `UiAction` and expressions as before.

## D-022 — ElevenLabs powers the live voice pipeline

- **Date** 2026-12-06
- **Status** accepted for this branch
- **Amends D-015, D-018 and D-019.** The phone or station mic sends 16 kHz mono audio to the hub. The hub streams candidate speech turns to Scribe Live and acts only on final transcripts. The scoped ElevenLabs agent receives chat and scene wording requests. It gets the last exchange during a chat follow-up. The hub applies its wake word, reply window and emergency rules and controls all device actions.
- **Playback.** ElevenLabs Flash supplies speech to the station speaker. On ALSA, new sentences can play while the PCM arrives. Complete sentences go into the existing WAV cache. The station uses the cached ElevenLabs voice or local synthesis if cloud speech fails before playback.
- **Configuration and data.** The live demo uses one server-side ElevenLabs key for Scribe, the agent and TTS. Candidate microphone audio goes to ElevenLabs before the hub can check the wake word. The agent also receives the text and context it needs to answer. Use Whisper explicitly for local transcription and the mock for rehearsal without keys or hardware.

## D-023 — Give visual fallback requests a current room image

- **Date** 2026-12-06
- **Status** accepted for this branch
- **Amends D-018 and D-022.** A separate private ElevenLabs agent with image input handles visual questions and searches that the local room model cannot answer. The hub attaches one recent unannotated JPEG from the OAK-D and includes up to three recent requests and the last reply from the current conversation. Plain chat continues through Qwen.
- The camera keeps one JPEG in memory. An upload happens only for a visual fallback when `ELEVENLABS_VISION_AGENT_ID` is set and a fresh frame is available. The response describes what is visible. Metric guidance and alerts rely on local inputs.

## D-024: Speech the rules do not understand goes to a router; safety stays rules-only
- **Date:** 2026-12-05
- **Renumbered (2026-12-06, at the final merge):** written as D-022, D-023 and D-024 on the unpushed branches `emirhan/voice-intent-v2` and `emirhan/world-confidence`; those numbers were already taken by the two ElevenLabs decisions on `bahadir/voice-elevenlabs`, which kept theirs.
- **Status:** proposed (branch `emirhan/voice-intent-v2`, not merged; Emirhan decides after measuring on the Jetson)
- **Extends:** D-007 (on-device voice), D-018 (scoped cloud model)
- **Decision:** `hub/intent.py` (regular expressions) stays the first and only judge of help, call, stop, yes, no and "I'm okay". When it says `unknown`, `hub/intent_router.py` may repair the sentence into a plain command (`INTENT_BACKEND=rules|fuzzy|gemma`): `fuzzy` picks the closest example sentence by letter similarity (no model); `gemma` asks a small function-calling model (FunctionGemma 270M, GGUF, llama-cpp-python) which of four functions to call. The router can only produce describe, find, check_in or relax, and its answer is parsed again before the brain sees it. Default `rules`: nothing changes. Also: a sentence that asks nothing (greeting, "you're welcome", "sorry") no longer opens the reply window, and "Help, am I?" (what Whisper tiny made of "How am I?") is a check-in, not a call for help.
- **Why:** the live run on the Jetson (Whisper tiny.en, phone microphone) turned "How am I?" into "Help, am I?" and started a fall alert, answered room talk with "Sorry, I didn't catch that" for as long as anyone spoke, and mis-heard other commands. The rules are right to be strict about safety, so the repair step sits behind them, not instead of them.
- **Not decided (needs a person):** a wake-word model in front of Whisper. It would cut the CPU load, but then an unaddressed "Help!" is never transcribed, so it needs its own trained keyword for help (and a trained "Kaira"). A bigger or different speech model (`base.en`, `small.en`, `distil-small.en`, Moonshine, Parakeet): measure with `scripts/bench_stt.py` on the Jetson first.
- **Consequence:** FunctionGemma is gated on Hugging Face and not in `requirements.txt` (rule 7); the `gemma` backend is tested with a fake model only. `fuzzy` needs no new package.
- **Amendment (2026-12-06, wordings and safety):** `hub/intent.py` now knows many more ways to say describe, find, check-in and relax (about 60 tested wordings, tests in `tests/test_hub_intent.py`). Two safety bugs found on the way, fixed here: "help me find my phone" and "help me breathe" started the fall alert (the word "help"), and "I can't breathe" started the breathing exercise instead of a call for help. Now "help me find / look / breathe / relax ..." is not an emergency; "I can't breathe", "trouble breathing", "chest pain", "heart attack", "I feel dizzy / faint" are (the same ask-then-call flow as "I fell"; "I'm okay" cancels a false alarm). Speech model benchmark on the Mac (macOS `say` voice plus noise, so weak evidence): tiny.en 86% of intents in 0.14 s, base.en 86% in 0.40 s, small.en 90% in 0.93 s, distil-small.en 67%; the fuzzy router adds 4 to 5 points. No reason yet to leave tiny.en; measure with real voices on the Jetson (`scripts/bench_stt.py`).

## D-025: Speech to text on the Jetson's GPU: a CUDA build of CTranslate2, after the demo
- **Date:** 2026-12-06
- **Status:** proposed (branch `emirhan/voice-intent-v2`; nothing built yet)
- **Extends:** D-007 (on-device voice)
- **Decision:** `STT_DEVICE=cpu|cuda|auto` and `STT_COMPUTE` exist in `voice/stt.py` (default `cpu`, no change; no CUDA or a GPU that fails to load falls back to the CPU and logs why). The GPU build itself is `scripts/build_ctranslate2_cuda.sh`, run on the Jetson when the station is not needed (40 to 90 minutes of CPU), then `STT_DEVICE=cuda` and `scripts/bench_stt.py`. Not doing: raising the Jetson's power mode (25 W to MAXN SUPER): Emirhan decided against it on 2026-12-06; the reason was not recorded.
- **Why:** the probe on the Jetson (`scripts/test_jetson.sh --probe`, 2026-12-06): JetPack R36.4.4, CUDA 12.6.11 with nvcc, 5.8 GB RAM free, but CTranslate2 4.9.2 and onnxruntime 1.23.2 are CPU only, so the GPU does nothing for us and Whisper competes with Chromium, the hub and the camera driver for the CPU (phrases took 4 to 23 s, "transcription is behind"). The Jetson AI Lab index (`pypi.jetson-ai-lab.io/jp6/cu126`) has ready GPU wheels for onnxruntime-gpu, torch and llama-cpp-python but only the CPU CTranslate2 from PyPI. Details and the other routes: `docs/gpu-speech.md`.
- **Consequence:** a wake-word model in front of Whisper stays undecided: it would cut the load, but an unaddressed "Help!" would never be transcribed, so it needs its own trained keyword for help. The CUDA build is a dependency decision (AGENTS.md rule 7) kept out of `requirements.txt`; the build script is untested.

## D-026: The radar and the descriptions show only what the camera is sure about
- **Date:** 2026-12-06
- **Status:** proposed (branch `emirhan/world-confidence`; the numbers are guesses, not measured on the real camera)
- **Extends:** D-004 (where things are), T-19 and T-31 (the room model)
- **Decision:** `hub/world.py` keeps the mean detection confidence of every thing (the last ten sightings count most) and shows it on the radar, in describe and in the chat context only if that mean is at least 0.6 (furniture 0.5). Seen once and in view right now, it counts at once only above 0.75. Out of sight, it stays on the map only above 0.7 or after 6 sightings. Kinds a room does not have never count (car, bicycle, kite, surfboard, skis, non-pet animals ...); unlikely kinds need more (skateboard 0.85, sports ball 0.8, food 0.7 to 0.8). All of it is set from `.env` (`WORLD_SHOW_CONF`, `WORLD_FURNITURE_CONF`, `WORLD_INSTANT_CONF`, `WORLD_MEMORY_CONF`, `WORLD_MEMORY_HITS`, `WORLD_CLASS_CONF`, `WORLD_IGNORE`); the defaults are built in. `find` is unchanged on purpose: it may still use a thing held up to the camera once.
- **Why:** things that are not there were drawn: one global threshold (0.5), a thing seen for one frame counted at once, and out-of-sight things were remembered at any confidence for 6 hours ("I remember a skateboard near the table").
- **Consequence:** a memory file from an older version has no confidence in it, so its things stay hidden until the camera sees them again. Watch the log line `thing confirmed: <kind>, confidence 0.xx` on the real camera and adjust; `world.dropped` counts what a threshold threw away per kind. No contract change (`SceneSnapshot` and `SeenObject` are as before).

## D-027: The companion is called Jonathan
- **Date:** 2026-12-06
- **Status:** accepted (Emirhan)
- **Decision:** the companion on the screen and its wake word are "Jonathan" (was "Kaira"). The project and repo stay KAIRA. `hub/intent.py` accepts the usual spellings (Johnathan, Jonathon, Jonatan ...) and, so a slip in the demo is not ignored, still the old name and its spellings. The agent prompt (`SYSTEM` in `hub/llm.py`), the Whisper prompt and the Scribe keyterm (`ELEVENLABS_STT_KEYTERMS`, also set by `scripts/test_jetson.sh`) say Jonathan.
- **Consequence:** the two ElevenLabs agents keep their own system prompts in the ElevenLabs dashboard: change "Kaira" to "Jonathan" there by hand. Internal names stay (`AUDIO_DEVICE=kaira`, `/tmp/kaira_*`, the `kaira-alert` webhook path).

## D-028: Speech plays on the phone, through the microphone page
- **Date:** 2026-12-06
- **Status:** accepted (Emirhan, last-minute: no station speaker)
- **Supersedes:** the speaker part of D-020 (speech still does not go into the earphone)
- **Decision:** `AUDIO_OUTPUT=phone`. The phone microphone page (D-019) already holds a WebSocket to the station; the station sends each sentence back on it as a WAV file and the page plays it with Web Audio (`voice/phoneout.py`, `voice/phonemic.py`). The player waits as long as the sentence lasts plus 0.3 s, so the station's microphone stays muted while the phone speaks. If no page is connected, the relay app plays it on the phone (`voice/earphone.py`), then the station speaker. `scripts/test_jetson.sh` sets it (`--no-phone-mic` goes back to the speaker).
- **Why:** the speakers are cancelled; the phone is on the table anyway, already has the page open and the tap that starts the microphone also allows the page to make sound. Bluetooth from the Jetson to a phone is not possible (a phone is not a Bluetooth speaker).
- **Consequence:** the Chrome page must stay in the foreground (split screen with the relay app): a backgrounded page stops both the microphone and the voice. Phone media volume up. Whole sentences only (no streaming), so a model reply starts a little later than with the ALSA speaker. Tested with headless Chrome on a Mac as the phone; not yet on the real Android phone.

---

## Open questions

- ~~Which LLM, if any, writes the spoken sentences and describes scenes?~~ Answered in D-018.
- ~~Which phone do we use (Android or iOS), and how do the phone and Jetson share a network?~~ Answered: an Android phone, and the Jetson joins its hotspot (D-020, T-16).
- ~~How does the emergency "Call" button work, and is n8n part of the build?~~ Answered in D-016 (proposed): an alert through an n8n webhook; the call itself stays simulated.
- Which model finds objects for "What's in front of me?" (T-19)? Options: YOLO on the OAK-D Lite (fixed labels, no Jetson load), an open-vocabulary detector on the Jetson (NanoOWL, YOLOE), or SAM 3 (needs Python 3.12, while JetPack 6 has 3.10, and is untested on the Orin Nano).
