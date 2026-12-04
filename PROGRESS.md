# Progress

**Status:** hardware picked up, repo set up, no code yet.
**Last updated:** 2026-12-04 20:10

## Demo goal

In one sentence: the person wearing the earphone gets stressed or falls, the station notices, and it speaks to them calmly through the speaker.

### Demo script (draft, about 2 minutes)

1. A teammate wears the OpenEarable. The station screen shows "All good" and a live heart rate.
2. Their heart rate rises (exercise or a simulated trigger). The station says something calming and suggests a breathing exercise.
3. The teammate "falls" in front of the camera. The station asks "Are you okay?" and shows an alert on screen.
4. Stretch: the teammate walks away and the station guides them back by voice.

## Task board

Status values: `todo`, `doing`, `done`, `blocked`. Claim a task by putting your name in **Owner**.

| ID | Task | Module | Owner | Status |
|---|---|---|---|---|
| T-01 | Boot the Jetson; note JetPack version, Python version, Wi-Fi; check the touchscreen and Hama speaker work | hub | | todo |
| T-02 | OpenEarable: pair with the phone app and see live data; then read it from a laptop or the Jetson in Python over BLE | earable | | todo |
| T-03 | Get Piper speaking a sentence through the Hama speaker on the Jetson | voice | | todo |
| T-04 | Hub skeleton: event bus, mock earable, mock voice; `python -m hub --mock` runs | hub | | todo |
| T-05 | Stress heuristic v0: heart rate above personal baseline triggers a `StressEvent` | hub | | todo |
| T-06 | OAK-D Lite on the Jetson: person detection running | vision | | todo |
| T-07 | Fall detection v0 (pose or bounding-box heuristic) emits a `FallEvent` | vision | | todo |
| T-08 | Touchscreen UI v0: status, live heart rate, big "I'm okay" button | ui | | todo |
| T-09 | Zone detection from RSSI (stretch) | earable | | todo |
| T-10 | Base station enclosure in Blender (Jetson and 7" screen), print | hardware | | todo |
| T-11 | Create the GitLab project, add the remote, push | infra | | todo |
| T-12 | Pitch deck and final demo script | docs | | todo |

## Blocked

Nothing yet. Format: `T-xx: what is blocking, what was tried, who can help`.

## Log

Newest at the bottom. Each entry has 3-5 lines: who (human or agent), what changed, what's broken, what's next.

- **2026-12-04 20:10 (Claude, for Emirhan):** Created README, AGENTS.md, DECISIONS.md, PROGRESS.md, docs/INTERFACES.md, .gitignore and .env.example. Switched the voice plan to local TTS by default (D-003). No code yet. Next: T-01, T-02 and T-04 in parallel.
