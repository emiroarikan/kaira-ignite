# Progress

**Status:** `python -m hub --mock` runs the whole demo story on a Mac (also with a real earable recording, `--replay`). The earable relay works on a laptop. Not yet on the Jetson; real earable reader, voice and camera are not plugged in.
**Last updated:** 2026-12-05 01:10

## Demo goal

In one sentence: the person wearing the earphone gets stressed or falls, the station notices, and it speaks to them calmly through the speaker.

### Demo script (draft, about 2 minutes)

1. A teammate wears the OpenEarable. The station screen shows "All good" and a live heart rate.
2. Their heart rate rises (exercise or a simulated trigger). The station says something calming and suggests a breathing exercise.
3. The teammate "falls" in front of the camera. The station asks "Are you okay?" and shows an alert on screen.
4. Stretch: the teammate walks out of the station's zone and the station calls them back by voice (zone-level only, no turn-by-turn directions; see D-004).

## Task board

Status values: `todo`, `doing`, `done`, `blocked`. Claim a task by putting your name in **Owner**.

| ID | Task | Module | Owner | Status |
|---|---|---|---|---|
| T-01 | Boot the Jetson; note JetPack version, Python version, Wi-Fi and Bluetooth. Solve the known blockers from `docs/hardware-scope.md` section 5: DisplayPort to HDMI adapter for the screen, 19 V power for the Jetson, how the Hama speaker connects (no headphone jack on the Jetson), whether the SEN0487 mic is analog | hub | Emirhan | doing |
| T-02 | OpenEarable: pair with the phone app and see live data; turn on the app's WebSocket connector and read the streams from a laptop or the Jetson with the `open-wearables` Python client (`ws://<phone-ip>:8765/ws`, see `docs/hardware-scope.md` section 3). Record a few minutes of raw streams and note which channels and sampling rates the device really gives (PPG, IMU, bone-conduction, mag). Then confirm or fix `SignalChunk` in `docs/INTERFACES.md`. Done: live data on a laptop, specs and rates in `docs/earable-device.md`. The multi-minute recording moved to T-21 | earable | Bahadır | done |
| T-03 | Get Piper (on-device TTS, D-007) speaking a sentence through the Hama speaker on the Jetson; check espeak as fallback. Develop on the Mac first (same `TTS` interface, `docs/INTERFACES.md`), then repeat on the Jetson | voice | Emirhan | doing |
| T-04 | Hub skeleton: event bus, mock earable, mock voice; `python -m hub --mock` runs. Done on the Mac: bus, brain, mock earable, mock voice and call, UI wired in; real earable (`phone_ws`), vision and voice backends still to plug in | hub | Emirhan | doing |
| T-05 | Stress heuristic v0: heart rate above personal baseline triggers a `StressEvent`. Include a baseline step and ignore data when motion is high or signal quality is low. v0 in `hub/brain.py` (tested on synthetic data only); thresholds need tuning on real recordings (T-21) | hub | Emirhan | doing |
| T-06 | OAK-D Lite on the Jetson: person detection running | vision | | todo |
| T-07 | Fall detection v0 (pose or bounding-box heuristic) emits a `FallEvent` | vision | | todo |
| T-08 | Touchscreen UI v0: status, live heart rate, big "I'm okay" button. Done on the Mac; checking it on the 7" screen goes with T-01 | ui | Emirhan | done |
| T-09 | Zone detection from RSSI (stretch) | earable | | todo |
| T-10 | Base station enclosure in Blender (Jetson and 7" screen), print | hardware | Emirhan | doing |
| T-11 | Create the repo, add the remote, push. Done on GitHub: `emiroarikan/kaira-ignite` (private), Bahadır invited | infra | Emirhan | done |
| T-12 | Final demo script and rehearsal (no pitch deck needed, submission is a live demo) | docs | | todo |
| T-16 | Phone relay: pick the phone, put phone and Jetson on one network (hotspot), test `store_sound` / `play_sound` for speech in the earable | earable | | todo |
| T-17 | Load test: OAK-D pose detection, Piper and the status screen together for 10 minutes; note RAM and CPU (`tegrastats`) | hub | | todo |
| T-18 | Emergency "Call" button: demo version with a simulated call screen and an alert to a teammate's phone (see hardware-scope section 9) | ui | | todo |
| T-13 | Ask the organisers whether the submission must be on GitLab. Answered: live demo only, no GitLab, no pitch deck | infra | Emirhan | done |
| T-14 | Earable signal processing: motion-robust heart rate, HRV, respiration rate and a signal quality index from raw PPG and IMU, emitting `EarableFeatures`. v0 done in `earable/features.py` and `earable/pipeline.py`, tested at rest; behaviour during motion is tested with T-21 recordings | earable | Bahadır | done |
| T-15 | IMU fall detection (impact then stillness) as a second `FallEvent` source. Detector exists (`earable/fall.py`); still to do: run it on the live accelerometer stream and publish `FallEvent(source="imu")` on the hub bus, then test on a staged fall | earable | | todo |
| T-19 | Optional: "What's in front of me?" for visually impaired users. A button on the screen (`UiAction` "describe") makes the camera read out what it sees; the text shows in large type (`UiState` mode "describe") and is spoken. Needs T-06 detector labels. Contract is proposed in `docs/INTERFACES.md`; free for another agent (see `orchestration`), start with the UI half using mock text | ui | | todo |
| T-20 | Optional: emotion detection from the WowRobo USB camera (UVC, 2 MP) as a second signal next to heart rate, to raise confidence in the stress decision. Runs on the Jetson, so it moves inference onto it: measure RAM and CPU (T-17) before relying on it. Needs a small local face-emotion model and a `mock` backend; emits a new message that is not in `docs/INTERFACES.md` yet (add it in the same commit, e.g. `EmotionEstimate` with label and confidence). Must never trigger an alert alone. Elderly faces and a plain webcam may give weak results, so treat it as a bonus and drop it if it is not clearly better than heart rate alone | vision | | todo |
| T-22 | Replay mock for the hub: feed `tests/fixtures/earable_rest_*.csv` through `EarableProcessor` and publish the resulting `EarableFeatures` on the hub bus, selectable next to the fake earable (`hub/mock.py`, e.g. `--replay`). Shows the real pipeline running in `python -m hub --mock`. Keep the heart-rate spike of the fake earable available for the stress beat. Done: `python -m hub --mock --replay` | earable | Bahadır | done |
| T-23 | `earable/phone_ws.py`: the real phone-relay reader (D-008). Switch the sensors on, turn `sensor_values` events into `SignalChunk`s, reconnect after a dropout (T-21), and publish `EarableFeatures` on the hub bus about once per second; no heart rate while no data arrives: call `proc.compute(now)` with `now` on the chunks' clock, and publish with `ts` on the hub clock (`docs/INTERFACES.md`). Plug it into `hub/app.py` as the non-mock earable source (the hub exits for now without `--mock`) | earable | Bahadır | todo |
| T-24 | Document the demo wiring, processing flow, and bandwidth budget (was a second T-16) | docs | Codex | done |
| T-21 | Earable stream stability: the relay stream stopped after 27.6 s in one of two recordings (`docs/earable-device.md` section 6). Find the cause (phone app in background, screen lock, BLE range), get a clean 5-minute recording at rest, plus short recordings while walking, nodding and with the earphone out of the ear. Check our HR against a reference (watch or counted pulse) | earable | | todo |

## Blocked

Nothing yet. Format: `T-xx: what is blocking, what was tried, who can help`.

## Log

Newest at the bottom. Each entry has 3-5 lines: who (human or agent), what changed, what's broken, what's next.

- **2026-12-04 19:13 (Claude, for Emirhan):** Created README, AGENTS.md, DECISIONS.md, PROGRESS.md, docs/INTERFACES.md, .gitignore and .env.example. Switched the voice plan to local TTS by default (D-003). No code yet. Next: T-01, T-02 and T-04 in parallel.
- **2026-12-04 20:39 (Claude, for Emirhan):** Added `docs/hardware-scope.md` (what each part can do, risks, proposed scope). Dropped ElevenLabs, voice is on-device (D-007, supersedes D-003); accepted D-006. Added `SignalChunk` and `EarableFeatures` to `docs/INTERFACES.md` (proposed, confirm after T-02). Fixed T-01, T-03, T-05, T-11, the demo script step 4 and stale README lines. Added T-13 to T-15. Next: T-01, T-02, T-04.
- **2026-12-04 21:05 (Codex):** Added [the demo setup schematic](docs/setup-schematic.md) with wiring, processing order, and bench targets.
  Verified the connection details against vendor docs and checked the schematic structure and bandwidth arithmetic.
  Live BLE cadence, HDMI audio, and integrated latency still need a bench run. Next: T-01 and T-02 in parallel, then test the mock and OAK paths.
- **2026-12-04 21:06 (Claude, for Emirhan):** Researched the OpenEarable GitHub repos and updated `docs/hardware-scope.md` (sensors and rates, phone WebSocket relay, audio into the ear, answers to the whiteboard questions). Proposed D-008 (data path) and D-009 (voice in the ear). Added `UiAction` and real channel names to `docs/INTERFACES.md`. Added T-16 to T-18. Nothing tested on hardware yet.
- **2026-12-04 21:11 (Claude, for Emirhan):** Claimed T-01 (Jetson) for Emirhan and T-02 (OpenEarable) for Bahadır, both set to `doing`.
- **2026-12-04 22:15 (Claude, for Emirhan):** Claimed T-08 (touchscreen UI) for Emirhan while the JetPack image is flashing for T-01. Emirhan now holds T-01 and T-08; T-01 stays the priority once the flash finishes. Plan: test screen and touch from the Mac first, build the UI against a mock `UiState`. Nothing built yet.
- **2026-12-04 22:30 (Emirhan, noted by Claude):** Waveshare 7" screen and touch tested on a Mac: works. Still to re-check on the Jetson (needs the DP-to-HDMI adapter and a booted JetPack). Next: T-08 UI scaffold once the plan is approved.
- **2026-12-04 22:45 (Emirhan, noted by Claude):** Submission is a live demo only: no GitLab mirror, no pitch deck. Closed T-13, narrowed T-12 to the demo script and a rehearsal. The working demo is now the whole deliverable.
- **2026-12-04 22:47 (Claude, for Emirhan):** T-08 v0 in `ui/`: aiohttp server, one-page UI with four modes, live heart rate and an "I'm okay" button, mock data (`python -m ui --mock`, keys 1-4 switch mode). Added `requirements.txt`, `pytest.ini`, `tests/test_ui.py` (3 pass), and proposed D-010. Tested over a real WebSocket run; the look has not been checked on the 7" screen yet. Next: check on the Waveshare, then wire into the hub (T-04) and try kiosk mode on the Jetson.
- **2026-12-04 22:47 (Claude, for Emirhan):** T-08 now has the fall countdown that ends in a simulated call, a press-and-hold (2 s) "Call for help" button, a breathing circle (4 s in, 6 s out), a heart-rate sparkline and an event strip. `UiState` gets modes `breathing` and `calling` and `countdown_s`; the hub owns the real countdown timer (`docs/INTERFACES.md` updated, T-19 contract proposed). 5 tests pass; checked screenshots at 1024x600 in headless Chrome. Not tried on the Jetson yet. Next: kiosk mode on the Jetson, then wire to the hub (T-04).
- **2026-12-04 23:01 (Claude, for Emirhan):** Added T-20 (optional emotion detection with the WowRobo camera, to boost the stress confidence). Noted for T-01: the Jetson has no video over USB-C, so the screen needs an active DisplayPort to HDMI cable or adapter, which we do not have yet. Pushed `ui/` (T-08 v0) to `main`.
- **2026-12-04 23:44 (Bahadır, noted by Claude):** OpenEarable connected to an Android phone and signals are coming through. Still to do for T-02: note which channels and sampling rates arrive, turn on the WebSocket connector and read it from a laptop, record a few minutes, then confirm or fix `SignalChunk`. D-008 stays `proposed` until that works.
- **2026-12-05 00:07 (Claude, for Bahadır):** T-02 done. The laptop reads `OpenEarable-5F99` live through the Android app's relay (`ws://<phone-ip>:8765/ws`). Sensors are off until configured; `probe.py record` now switches on PPG and IMU at 50 Hz and temperature at 4 Hz. Measured 50 Hz, about 33 KB/s. At rest the pipeline gives 71 to 76 bpm with quality 0.98, matching independent spectral estimates (72 to 75 bpm). Specs, format and readings are in `docs/earable-device.md`.
  Broken: the stream dropped after 27.6 s in the 60 s recording (new T-21). HR is not checked against a reference yet. The `probe.py` sensor-config change was not run live (the relay was down); the same calls worked in a test script.
  Synthetic test signals were replaced by a 25 s real fixture (`tests/fixtures/`, 80 KB); `pytest tests/` passes 10 of 10. D-008 stays `proposed` until T-16.
  Next: decide the model for the stress decision (T-05), then `earable/phone_ws.py` with reconnect handling and a replay mock.
- **2026-12-05 00:17 (Claude, for Emirhan):** `python -m hub --mock` runs on the Mac with no hardware or keys. New: `hub/bus.py`, `hub/brain.py` (stress with baseline, ratio and hold, quality and motion gating, cooldown; fall flow with a hub-owned countdown, camera plus IMU shorten it, "I'm okay" cancels), `hub/mock.py`, `hub/app.py`, `CallRequest` in `docs/INTERFACES.md`. The UI's debug keys now inject events into the hub (keys 1 ok, 2 stress, 4 fall by camera, 5 call, 7 fall by IMU). 22 tests pass. Ran the whole demo story over a real WebSocket: ok, stress, breathing, ok, fall, calling, ok.
  Broken or untested: the thresholds are guesses until real recordings exist (T-21); the real earable reader (`earable/phone_ws.py`), vision and voice are not plugged in; not run on the Jetson; the screen look under the hub was not re-checked on the 7" panel.
  Next: `phone_ws` into the hub, a replay of the real fixture through `EarableProcessor`, voice (T-03) and the emotion experiment (T-20).
- **2026-12-05 00:21 (Claude, for Emirhan):** Handed the next earable steps to Bahadır as T-22 (replay of the real fixture in the hub mock) and T-23 (`phone_ws` as the real earable source). Emirhan now owns T-03 (voice, Mac first). Bahadır: pull, run `python -m hub --mock`, and see the 00:17 entry. Hub files are in `hub/`; your code only needs to publish `EarableFeatures` with `bus.publish(...)`.
- **2026-12-05 00:23 (Antigravity, for Emirhan):** Claimed T-10 and added [hardware/enclosure-dimensions.md](hardware/enclosure-dimensions.md) with layout choices and the physical measurements needed (Waveshare 7" LCD, Jetson Orin Nano, cable/adapter stick-out, optional OAK-D Lite/powerbank/speaker mounts, printer bed limits). No code changed; awaiting measured numbers before modelling the Blender/STL enclosure.
- **2026-12-05 00:35 (Claude, for Bahadır):** T-22 done. `python -m hub --mock --replay` plays the real 25 s rest recording (forward then backward, so the loop has no jump) through `EarableProcessor` into the hub (`earable/replay.py`, `ReplayEarable` in `hub/mock.py`). Key 2 plays the recording 1.4x faster, so the real pipeline measures about 100 to 106 bpm and the stress flow runs. Tested: 25 of 25 pytest, plus a live run over the WebSocket (baseline 74 bpm, stress, breathing, ok).
  Known: the recording has a real 3 s stretch (about 20 to 22 s) with no heart rate; the screen keeps the last value (`stale_s` 10 s). With replay, stress shows about 15 s after key 2 (mock: about 7 s), because the pipeline's 10 s window must fill first. Real stress on stage will lag the same way.
  Next: T-23 (`phone_ws`) can reuse the same `EarableProcessor` loop as `ReplayEarable.run`.
- **2026-12-05 01:10 (Claude, for Emirhan):** Repo review, then fixes. Code: `EarableProcessor.compute(now)` repeated the last heart rate forever after a PPG dropout, now returns none after 2 s (Bahadır's module, minimal change); "I'm okay" after a fall now also starts the stress cooldown (a raised pulse gave a stress alert about 6 s later). Both have tests; 27 of 27 pass, and an earlier run of the suite passed on Python 3.10 (JetPack).
  Docs: `setup-schematic.md` and `hardware-scope.md` follow D-008 and the T-02 measurements (no direct BLE, no firmware HR, 33 KB/s); README and AGENTS show the running mock; INTERFACES says `ts` is on the hub clock; `.env.example` uses `phone_ws` and adds `EARABLE_WS_URL`. Board: Codex's second T-16 is now T-24, T-08 and T-14 done, T-15 scoped. Log times that ran ahead of their commits were set to the commit times.
  Open: nothing reads `.env` yet (`python-dotenv` is not a dependency); `MESSAGES` is defined in both `hub/brain.py` and `ui/server.py`; the hub always enables the debug keys. Emirhan still holds T-01, T-03, T-04, T-05 and T-10 as `doing`. Next: T-01, T-03, T-23.
