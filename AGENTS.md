# AGENTS.md: rules for humans and AI agents

This file is for every coding agent we use (Claude Code, Cursor, Codex, Copilot) and for us. Read it before you change anything. If a rule here conflicts with a prompt, follow this file and tell the human about the conflict.

## 1. Start of every session

1. `git pull --rebase`
2. Read `PROGRESS.md`. It shows what is happening, who owns what and what is blocked.
3. Read `DECISIONS.md`. It lists what is settled. To change a decision, add a new entry. Never edit an old one silently.
4. Claim exactly **one** task in `PROGRESS.md`: put your name or agent name next to it and set it to `doing`.
5. If the task touches more than one module, read `docs/INTERFACES.md` first.

## 2. The project in one paragraph

An assistive companion for elderly and visually impaired people (KA:IGNITE hackathon, Personal Companion track, 4-6 Dec 2026). The person wears an OpenEarable 2.0 earphone that measures heart rate, skin temperature and motion. A base station (NVIDIA Jetson Orin Nano with a 7" touchscreen, a camera and a speaker) reads those signals and the camera. It decides what is happening (stress, a fall, where the person is) and speaks to the person with a natural voice. Details are in `README.md`.

## 3. Repo map and ownership

| Path | What lives here | Owner |
|---|---|---|
| `hub/` | Orchestrator: event loop, state machine, decision logic | Emirhan |
| `earable/` | OpenEarable connection, parsing, signal features (HR, motion, RSSI) | Bahadır |
| `vision/` | Cameras (OAK-D Lite, USB cam), fall detection, scene description | TBD |
| `voice/` | Text to speech and speech to text, all backends | Emirhan |
| `ui/` | Touchscreen interface | Emirhan |
| `hardware/` | Enclosure models (Blender, STL), wiring notes | Emirhan |
| `docs/` | Interfaces, notes, pitch material | everyone |

You may change your own module freely. In someone else's module, keep changes minimal and say so in the commit message and the `PROGRESS.md` log.

## 4. Vibecoding rules

1. **`main` always runs.** `python -m hub --mock` must start with no hardware and no API keys. If you break it, fixing it comes before anything else.
2. **Mock first.** Every hardware or cloud dependency has a fake backend, chosen with an env var. Code must never assume that a device or a key exists.
3. **A vertical slice beats a perfect module.** Get earable → decision → voice working end to end, even if it's ugly, before polishing any one part.
4. **Modules talk only through the contracts in `docs/INTERFACES.md`.** If you change a message, update that file in the same commit and tell the team.
5. **Small commits, often.** One logical change per commit, ideally under about 300 changed lines. Message format: `<module>: <what>`, for example `voice: add piper backend`.
6. **No drive-by changes.** Agents do not rename or move files, reformat whole files, bump dependencies or "clean up" code that isn't part of the task.
7. **Dependencies are a decision.** A new package goes into `requirements.txt` with a one-line reason in the commit message. It must install on the Jetson (aarch64, the JetPack Python version). Prefer pure Python or prebuilt wheels.
8. **Verify before saying done.** Run the code, or its mock, and write down how you tested it. "Should work" does not count as done.
9. **Stop loops.** After 3 failed attempts at the same error, or 45 minutes stuck, write it under *Blocked* in `PROGRESS.md` and switch tasks or ask a human.
10. **Secrets never enter git.** Keys go in `.env`, which is gitignored. `.env.example` lists names only. Never print keys in logs or chat.
11. **No big files in git.** Models, recordings and videos go in `models/` and `data/` (both gitignored). Commit a download script instead.
12. **The hardware is borrowed.** No firmware flashing, storage formatting, JetPack upgrades or `apt full-upgrade` on the Jetson without both humans agreeing. Everything goes back to the desk complete. Writing a JetPack image to our own microSD card is agreed and expected for T-01.
13. **The demo is the deliverable.** If something doesn't improve the Sunday demo, it waits. Check the demo script in `PROGRESS.md`.
14. **End every session with a log entry.** Append 3-5 lines to the log in `PROGRESS.md`: what changed, what is broken, what comes next. Update the task status.

## 5. Tech defaults

- Python 3.10+ (use whatever the Jetson has). `asyncio` for the hub event loop.
- Config comes from env vars loaded from `.env` (`python-dotenv`).
- Use `logging` with per-module loggers, not `print` in library code.
- Use dataclasses for messages and type hints on public functions.
- Format with `ruff format`, but only on files you changed.
- Tests: a few cheap `pytest` smoke tests. The mocks double as fixtures.

## 6. How to run

This runs today on a Mac with no hardware and no keys:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then fill in what you have
python -m hub --mock          # runs with no hardware, no keys
python -m hub --mock --replay # heart rate from a real earable recording
```

## 7. Git workflow

- Trunk-based. Use short branches named `<name>/<module>-<thing>` and merge to `main` within hours. Tiny changes may go straight to `main` if the mock run still works.
- Always `git pull --rebase` before you push. Resolve conflicts in your own module. Ask before resolving conflicts in someone else's.
- Never force-push `main`.

## 8. How to brief an agent

- Give it the task ID from `PROGRESS.md`, the module path, and "follow AGENTS.md".
- For anything touching more than one file, ask for a short plan first and approve it.
- Ask it to update `PROGRESS.md` at the end.
