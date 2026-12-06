# Runbook: connect everything and test it

Two passes. **Pass A** runs the whole station on the Mac (fast to debug). **Pass B** moves it onto the Jetson alone, which is what we demo. Both use the same code and the same two commands:

```bash
python -m hub.doctor --deep --phone ws://<phone-ip>:8765/ws   # what is ready, what is not, how to fix it
scripts/run_station.sh --phone ws://<phone-ip>:8765/ws         # check, start the hub, open the screen
```

`run_station.sh` runs the hub in **live** mode: only real parts, nothing faked. A missing part is simply absent; the log says which (`earable: none`, `camera: none`). `--mock` instead fakes what is missing.

---

## What talks to what

| Part | Connects to | How |
|---|---|---|
| OpenEarable | phone (OpenWearables app) | Bluetooth; app → Settings → Connectors → Network Connector on |
| phone | Mac / Jetson | Wi-Fi WebSocket `ws://<phone-ip>:8765/ws`; **same network** (phone hotspot is the safe choice) |
| OAK-D Lite | Mac / Jetson | USB-C data cable, **USB 3 port, short original cable** (it linked at USB 2 on the long one) |
| speaker | Mac / Jetson | Mac: built-in or any; Jetson: the Hama's 3.5 mm plug in the screen's headphone jack (HDMI audio), `AUDIO_DEVICE=kaira` (`docs/setup-schematic.md`) |
| 7" screen | Jetson | DisplayPort → HDMI cable, plus USB for touch |

## Pass A: everything on the Mac

1. **Network:** Mac and phone on the phone's hotspot. In the app, turn on the Network Connector and note the IP it shows.
2. **Earphone:** pair it in the app, check you see live data in the app.
3. **Camera:** plug the OAK into the Mac (USB 3).
4. **Check:**
   ```bash
   cd ~/Desktop/Workspace/"KAIRA IGNITE" && source .venv/bin/activate && git pull
   pip install -r requirements.txt
   python -m hub.doctor --deep --phone ws://<phone-ip>:8765/ws
   ```
   Every line should be `ok`. `OAK boot ... USB SUPER` is best; `HIGH` (USB 2) works but is slower.
5. **Start:** `scripts/run_station.sh --phone ws://<phone-ip>:8765/ws --camera-window --listen`
   The voice is whatever `TTS_BACKEND` says in `.env` (ElevenLabs if a key is set; pass `--voice say` for the Mac voice). Two windows open: the face (1024x600) and the camera view with person boxes.
6. **Test, in this order** (each line: what you do → what must happen):

| # | Do | Expect |
|---|---|---|
| 1 | Wear the earphone, sit still 10 s | Heart rate in the top-right pill; after ~8 s the baseline is learned (log: `baseline heart rate`) |
| 2 | Walk out of the camera view, wait 15 s, walk back in | "Hello! It's lovely to see you." Eyes follow you left and right |
| 3 | Tap **How am I?** | It says your heart rate ("nice and steady, at 72 beats a minute") |
| 4 | Tap **What's around?** | It names the nearest things with direction and distance; the map shows them |
| 5 | Put a cup or phone in view, then tap **Find my… → Cup** | "Your cup is …"; with depth, it guides you from where you stand; the arrow points the same way |
| 6 | Tap **Breathe** | Breathing screen, face breathes with you; **I feel better** ends it |
| 7 | Raise your pulse (stairs, 30 squats) | After ~4 s above 120% of baseline: calming words, then the breathing exercise |
| 8 | Fall in front of the camera (lie down on a mat, stay still 2 s) **or** press key `4` | "Oh! Are you alright?" and a 20 s countdown; **I'm okay** cancels; otherwise it goes to "calling" (simulated) |
| 9 | Take the earphone out and put it on the table | No fall alarm (an IMU fall needs the earphone in the ear) |
| 10 | Press `0` | A reminder ("Time for your morning tablets.") |
| 11 | (with `--listen`) Say "Jonathan, where is my phone?" | "Listening…" badge, "You said …" bubble, then the answer |
| 12 | (with `--listen`) Say "Help!" (no wake word needed) | "Shall I call for help?"; say "yes" (calls) or "I'm okay" (cancels) |
| 13 | Tap any button (you face the station), turn your head 90° right, say "Jonathan, what's around me?" | Directions change with your head: what was on your left is now behind you; the arrow on "You" turns (keys `[` `]` fake it) |
| 14 | Speech on the phone (D-028): with `AUDIO_OUTPUT=phone` and the mic page open, say "Jonathan, how am I?" | The answer plays on the phone (media volume up; tap once if the page says so), the station does not answer itself |
| 15 | Phone microphone: set `MIC_BACKEND=phone` in the Jetson's `.env`, start with `--listen --phone ws://<phone-ip>:8765/ws`, open the `https://<jetson-ip>:8443/` URL from the start log (or `python -m hub.doctor`) in the phone's Chrome. First time only: Advanced, then Proceed, tap Start microphone, allow the microphone. Then add the page to the home screen: from then on it starts by itself when opened. Only the earphone relay's phone may send audio. Say "Jonathan, how am I?" | The page says "Connected" and its bar moves; the station shows "Listening…" and answers. Another device on the hotspot gets 403 (log: "refused"). Lock the phone's screen: the station goes deaf (log: "phone microphone disconnected"). Phone and Jetson must be on the same network (the hotspot) |

For the ElevenLabs voice path, set `STT_BACKEND=elevenlabs`, `LLM_BACKEND=elevenlabs`, and `TTS_BACKEND=elevenlabs` in the station's ignored `.env`. Supply `ELEVENLABS_API_KEY` with speech-to-text, text-to-speech and agent access, plus the `ELEVENLABS_AGENT_ID` for the agent configured with the `SYSTEM` prompt in `hub/llm.py`. `ELEVENLABS_VOICE_ID` is optional. The station defaults to Scribe v3 Live and English, with “Jonathan” as a recognition hint. Set `ELEVENLABS_STT_MODEL=scribe_v2_realtime` to select Scribe v2 Realtime or tune the comma-separated `ELEVENLABS_STT_KEYTERMS`.

For visual fallback, set `ELEVENLABS_VISION_AGENT_ID` in the station's ignored `.env` to a separate private ElevenLabs agent with an image-capable model such as Gemini 3.5 Flash-Lite. Turn on text-only mode and file attachments for that agent. With the OAK running, “Jonathan, find my eyeglasses” or a visual question can send one recent camera JPEG and recent dialogue to ElevenLabs. A missing or stale image uses the usual fallback. Allow up to five seconds for the image turn. Creator supports this workflow, and image uploads, text turns and model usage are metered.

Run `python -m hub.doctor --deep` to verify the Scribe session and time a sample agent reply. With the phone mic or a local mic, say “Jonathan, how am I?”, “Jonathan, where is my phone?”, and “Jonathan, tell me something nice”. Ask a follow-up within the reply window, then try “stop” while it speaks. The hub sends candidate speech segments to ElevenLabs and applies the wake word, reply window and emergency rules to finalized text. Agent requests are limited to chat and scene wording.

For a network outage, press `t` and type a sentence or use the touchscreen. Cached ElevenLabs speech and Piper remain available. For offline microphone input, select `STT_BACKEND=whisper` and download its model ahead of time with `bash scripts/download_whisper.sh`.

Keys on the keyboard (mock and live): `1` I'm okay, `2` stress (fake earable only), `4` fall by camera, `5` call, `7` fall by IMU, `8` fake person in/out (mock), `9` move the fake cup and phone (mock), `0` next reminder, `[` `]` turn the fake head, `b` earphone button, `t` type a sentence as if spoken.

**Fall beat on stage:** a second fall (key `4` or `7`, or a real one) within 15 s of tapping **I'm okay** is ignored on purpose (`fall_ignore_after_ok_s` in `hub/brain.py`), so wait 15 s between two fall beats. During a fall alert or a call, a spoken plain "no" ("nope", "no I'm not") does not cancel: the countdown carries on, and "No, help me" counts as help. To cancel by voice say "I'm okay", "I'm fine", "cancel", "never mind" or "stop", or tap **I'm okay**. The earphone button never cancels a call.

## Pass B: the Jetson alone

One-time setup (internet needed once):

```bash
# The Jetson has no GitHub login: copy the code from the Mac first with scripts/test_jetson.sh --sync-only
ssh <user>@192.168.55.1                    # USB-C link, or the Jetson's Wi-Fi IP
cd ~/kaira-ignite
bash scripts/setup_jetson.sh               # venv, packages, Piper voice, OAK model download; prints the sudo steps
```

The sudo steps it prints (do them once, **both of you agree first**, AGENTS.md rule 12): the Luxonis udev rule for the OAK (then replug it), and optionally `sudo apt install -y espeak-ng` as the fallback voice. In `.env` set `TTS_BACKEND` (`elevenlabs` with `ELEVENLABS_API_KEY`, or `piper`), `EARABLE_WS_URL=ws://<phone-ip>:8765/ws`, and `AUDIO_DEVICE` if `aplay -l` shows the speaker is not card 0 (ours: `kaira`).

Every time:

1. Jetson, phone on the same hotspot (`nmcli dev wifi connect <hotspot> password <pw>`). OAK in a USB 3 port, speaker in, screen on.
2. `python -m hub.doctor --deep` (on the Jetson) → all `ok`. `aplay /tmp/kaira_hello.wav` must be audible.
3. On the Jetson's own desktop (or `ssh` with `DISPLAY=:0`): `scripts/run_station.sh`
   It opens Chromium in kiosk mode on the 7" screen. To leave kiosk: `Alt+F4`, or `pkill chromium`.
4. Run the same test table as in Pass A. Also watch `tegrastats` for 10 minutes (T-17): RAM, CPU, temperature.

Autostart at login (optional, for the demo table): create `~/.config/autostart/kaira.desktop`:

```ini
[Desktop Entry]
Type=Application
Name=KAIRA station
Exec=bash -c "cd ~/kaira-ignite && scripts/run_station.sh >> ~/kaira.log 2>&1"
```

## Demo day: one command

On the Jetson: `scripts/demo.sh` (add `--phone ws://<phone-ip>:8765/ws` to skip the search). It stops a station left over from an earlier run, finds the phone relay on the network by itself (port 8765 on the /24) and allows the phone's addresses for the microphone page, then checks the network, the phone relay, the OAK, the screen, the speaker (plays a test sentence), prebakes the voice, stops an old hub, turns the reminders off, lists which cable or phone step is still yours, then starts `run_station.sh` with listening on. `--check` only checks, `--mock` rehearses with fake parts, `--update` pulls first. Output is also in `~/kaira-demo.log`.

From the Mac, run `scripts/test_jetson.sh` (Mac, Jetson and phone on the same network; the ssh password is asked once). It locates the Jetson, copies this checkout (rsync of the tracked files, so it runs whatever branch is checked out on the Mac) and starts `demo.sh` with the ElevenLabs pipeline and station speaker. The Jetson's `.env` supplies the key and text agent ID. The script forwards `ELEVENLABS_VISION_AGENT_ID` if it is configured on the Mac. Use `--check` for diagnostics, `--sync-only` to copy without starting, `--probe` to report what the Jetson's GPU can use, `--env NAME=value` to set a value in the Jetson's `.env` first (for example `--env INTENT_BACKEND=fuzzy`), `--whisper` to opt into offline transcription, or `--no-phone-mic` (the phone microphone is the default). No ElevenLabs key or no internet: it falls back to Whisper, Piper and fixed sentences with a warning. The phone microphone address is printed just before the start. With the phone microphone, keep the OpenWearables app and the Chrome microphone page in split screen.

## Other switches worth knowing

- `INTENT_BACKEND=rules|fuzzy|gemma` (D-024): what happens to speech the rules did not understand. Default `rules`. Safety words always stay with the rules. `gemma` is experimental.
- `STT_DEVICE=cpu|cuda|auto` (D-025): Whisper on the GPU needs a CUDA build of CTranslate2, see [gpu-speech.md](gpu-speech.md). Default `cpu`.
- `WORLD_*` (D-026): the radar and descriptions show only what the camera is sure about. Watch the log line `thing confirmed: <kind>, confidence 0.xx` and adjust.
- `/camera` on the station shows the detection view and the stereo depth view side by side.

## When something does not work

| Symptom | Fix |
|---|---|
| `OAK camera not found` | Other cable or port; on the Jetson the udev rule; `X_LINK_DEVICE_NOT_FOUND` once after boot is normal, it retries every 5 s |
| No heart rate | Doctor's `phone relay` line; same network? app in the foreground, screen on (T-21); earphone fit (the pulse needs good skin contact) |
| Silent | `python -m voice "Hello" -o /tmp/h.wav && aplay /tmp/h.wav` (Mac: `afplay`); set `AUDIO_DEVICE`; voice falls back to the log if Piper fails, see the hub log |
| Eyes look the wrong way | The hub mirrors the camera (it faces you). If the camera is mounted rotated, flip it in `hub/brain.py` `_presence` |
| Describe/find say "my eyes aren't ready" | Camera not running or no snapshot for 5 s: check `/camera` |
| Something crashed | The hub restarts the task by itself and logs `... crashed; restarting`; send the log to the team |

## Before the demo

- `REMINDERS_FILE` with only the reminders you want (or none) so nothing fires mid-pitch; key `0` still triggers one on cue.
- Run `python scripts/prebake_voice.py` with internet (T-29), so the fixed sentences play from `models/tts_cache/`.
- The OAK model is cached after the first run; run `python -m vision.oak` once on the venue network day before anyway.
- Without `N8N_WEBHOOK_URL` the call is **simulated** and the screen says so; with it, the family gets a message (`docs/alerts-and-cloud-voice.md`). Either way, no phone call is placed. Don't claim one.
