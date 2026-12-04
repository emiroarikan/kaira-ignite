# Progress

**Status:** hardware picked up, repo set up, no code yet.
**Last updated:** 2026-12-04 21:05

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
| T-02 | OpenEarable: pair with the phone app and see live data; turn on the app's WebSocket connector and read the streams from a laptop or the Jetson with the `open-wearables` Python client (`ws://<phone-ip>:8765/ws`, see `docs/hardware-scope.md` section 3). Record a few minutes of raw streams and note which channels and sampling rates the device really gives (PPG, IMU, bone-conduction, mag). Then confirm or fix `SignalChunk` in `docs/INTERFACES.md` | earable | Bahadır | doing |
| T-03 | Get Piper (on-device TTS, D-007) speaking a sentence through the Hama speaker on the Jetson; check espeak as fallback | voice | | todo |
| T-04 | Hub skeleton: event bus, mock earable, mock voice; `python -m hub --mock` runs | hub | | todo |
| T-05 | Stress heuristic v0: heart rate above personal baseline triggers a `StressEvent`. Include a baseline step and ignore data when motion is high or signal quality is low | hub | | todo |
| T-06 | OAK-D Lite on the Jetson: person detection running | vision | | todo |
| T-07 | Fall detection v0 (pose or bounding-box heuristic) emits a `FallEvent` | vision | | todo |
| T-08 | Touchscreen UI v0: status, live heart rate, big "I'm okay" button | ui | | todo |
| T-09 | Zone detection from RSSI (stretch) | earable | | todo |
| T-10 | Base station enclosure in Blender (Jetson and 7" screen), print | hardware | | todo |
| T-11 | Create the repo, add the remote, push. Done on GitHub: `emiroarikan/kaira-ignite` (private), Bahadır invited | infra | Emirhan | done |
| T-12 | Pitch deck and final demo script | docs | | todo |
| T-16 | Phone relay: pick the phone, put phone and Jetson on one network (hotspot), test `store_sound` / `play_sound` for speech in the earable | earable | | todo |
| T-17 | Load test: OAK-D pose detection, Piper and the status screen together for 10 minutes; note RAM and CPU (`tegrastats`) | hub | | todo |
| T-18 | Emergency "Call" button: demo version with a simulated call screen and an alert to a teammate's phone (see hardware-scope section 9) | ui | | todo |
| T-13 | Ask the organisers whether the submission must be on GitLab; if so, mirror the repo | infra | | todo |
| T-14 | Earable signal processing: motion-robust heart rate, HRV, respiration rate and a signal quality index from raw PPG and IMU, emitting `EarableFeatures` | earable | | todo |
| T-15 | IMU fall detection (impact then stillness) as a second `FallEvent` source | earable | | todo |
| T-16 | Document the demo wiring, processing flow, and bandwidth budget | docs | Codex | done |

## Blocked

Nothing yet. Format: `T-xx: what is blocking, what was tried, who can help`.

## Log

Newest at the bottom. Each entry has 3-5 lines: who (human or agent), what changed, what's broken, what's next.

- **2026-12-04 20:10 (Claude, for Emirhan):** Created README, AGENTS.md, DECISIONS.md, PROGRESS.md, docs/INTERFACES.md, .gitignore and .env.example. Switched the voice plan to local TTS by default (D-003). No code yet. Next: T-01, T-02 and T-04 in parallel.
- **2026-12-04 21:00 (Claude, for Emirhan):** Added `docs/hardware-scope.md` (what each part can do, risks, proposed scope). Dropped ElevenLabs, voice is on-device (D-007, supersedes D-003); accepted D-006. Added `SignalChunk` and `EarableFeatures` to `docs/INTERFACES.md` (proposed, confirm after T-02). Fixed T-01, T-03, T-05, T-11, the demo script step 4 and stale README lines. Added T-13 to T-15. Next: T-01, T-02, T-04.
- **2026-12-04 21:05 (Codex):** Added [the demo setup schematic](docs/setup-schematic.md) with wiring, processing order, and bench targets.
  Verified the connection details against vendor docs and checked the schematic structure and bandwidth arithmetic.
  Live BLE cadence, HDMI audio, and integrated latency still need a bench run. Next: T-01 and T-02 in parallel, then test the mock and OAK paths.
- **2026-12-04 21:40 (Claude, for Emirhan):** Researched the OpenEarable GitHub repos and updated `docs/hardware-scope.md` (sensors and rates, phone WebSocket relay, audio into the ear, answers to the whiteboard questions). Proposed D-008 (data path) and D-009 (voice in the ear). Added `UiAction` and real channel names to `docs/INTERFACES.md`. Added T-16 to T-18. Nothing tested on hardware yet.
- **2026-12-04 22:00 (Claude, for Emirhan):** Claimed T-01 (Jetson) for Emirhan and T-02 (OpenEarable) for Bahadır, both set to `doing`.
