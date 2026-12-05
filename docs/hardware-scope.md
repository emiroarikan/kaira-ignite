# Hardware and scope

What we hold, what each part can do for the Personal Companion idea, and what we should therefore build.

> Voice is on-device (DECISIONS.md D-007); there is no ElevenLabs key. Section 3 is based on the OpenEarable GitHub repos.
>
> Written from general knowledge of these products, not from datasheets. Anything marked **VERIFY** must be checked on the real hardware before we rely on it. See the smoke-test list at the end.

Related: [README](../README.md) (idea, architecture, plan).

## 1. Short version

- **Compute is strong.** The Jetson Orin Nano can run vision models and a Python hub with room to spare. A Raspberry Pi is not needed for the core demo.
- **The OAK-D Lite is the best asset for safety.** It runs neural networks on the camera itself and gives depth, so fall detection and "describe the scene" are realistic.
- **The OpenEarable is the highest-risk part.** Everything about stress and guidance depends on getting a live data stream out of it. Test this first.
- **Three things in the kit will not work out of the box:** display connection, power for the Jetson, and the microphone. See section 5.
- **Recommended scope:** one solid end-to-end loop (calming), plus one stretch feature (camera safety). Drop BLE guidance to "zone-level, only if time allows".

## 2. Inventory and what each part gives us

| Item | What it gives us | Use in project | Notes |
|---|---|---|---|
| OpenEarable 2 | Raw PPG (4 channels), optical skin temperature, 9-axis IMU, bone-conduction accelerometer, barometer, two mics, speaker, BLE with LE Audio. Details in section 3 | Stress signals, head motion, BLE signal strength for zones, audio into the ear | Streams over BLE. No heart rate computed on the device, we process the raw PPG ourselves. Prototype, non-medical use only |
| Jetson Orin Nano Dev Kit | GPU compute, USB, DisplayPort, 40-pin GPIO, I2C, Wi-Fi and Bluetooth card (VERIFY it is fitted) | The hub. Runs the earable reader, camera pipeline, decision logic, on-device voice, optional API calls | Needs JetPack flashed to the microSD. Plan time for setup |
| OAK-D Lite | Stereo depth, 4K colour, on-board neural network inference over USB-C | Person detection, pose, fall detection, scene frames for the LLM | Runs models without loading the Jetson. Needs the DepthAI library |
| WowRobo USB camera, 2 MP | Plain USB (UVC) video | Backup or second view | Probably redundant if OAK-D Lite works |
| Waveshare 7" LCD (H) | 1024x600 display, touch | Status screen for the demo: heart rate, state, last message | Not essential for the product, very useful for the pitch |
| Hama Speaker E80 | Audio out | Voice output at the station | VERIFY connection type (3.5 mm, USB or Bluetooth) |
| DFRobot SEN0487 mic | Microphone | Voice input at the station | VERIFY output type. See risk 3 |
| Boardoza BNO055 | 9-axis IMU with on-chip orientation fusion, over I2C | Head direction or motion reference, bench testing of fall logic | Connects to the Jetson 40-pin header. Earable IMU may make it unnecessary |
| 64 GB microSD | Jetson storage | OS and project | A1 card is slow. Fine for this, but keep the image lean |
| Powerbank 20000 PD65W | Portable power | Run the station without a wall socket | See risk 2 |
| USB-C cable 3 m | Power or data | Camera or display link | USB 2.0 speed only. Do not use it for the OAK-D Lite if speed matters (VERIFY) |
| Breadboard, jumpers | Wiring | BNO055, any small sensor nodes | |

Not in hand: Raspberry Pi 5, Arduino UNO Q, Arduino Nano ESP32. Do not plan around them. Raspberry Pi Pico 2 W is available any time (extra BLE nodes or sensor nodes).

## 3. OpenEarable 2: what the GitHub repos say

Checked on 2026-12-04 in the `OpenEarable` GitHub organisation (firmware `open-earable-2`, phone app `app`, `open_earable_flutter`, `open-earable-python`, `protocol`).

**Sensors and sampling rates (from the firmware drivers):**

| Sensor | Part | Channels | Rates |
|---|---|---|---|
| PPG | MAXM86161 | red, IR, green, ambient | 8 Hz to 4096 Hz. Four-channel operation up to about 400 to 1024 Hz depending on integration time. Typical choice 100 to 400 Hz |
| IMU | BMX160 | acc xyz, gyro xyz, mag xyz | 25, 50, 100, 200, 400, 800 Hz |
| Bone-conduction accelerometer | BMA580 | xyz | 25 Hz up to 6400 Hz |
| Optical temperature | MLX90632 | 1 | 1 to 64 Hz. Infrared, contactless, slow |
| Barometer | (not checked) | temperature, pressure | |
| Microphones | PDM | inner, outer | 48 kHz default |

**How data reaches a computer:**

- The firmware streams raw sensor packets over BLE. Rates are set through the app or library (`set_sensor_configuration`, for example `"Accelerometer"` to `"100Hz"`).
- **No heart rate comes from the firmware.** The phone app has a heart tracker with PPG filtering and a beat detector (`open_wearable/lib/apps/heart_tracker/`, Dart), which is a good reference for our own Python version.
- **The phone app can act as the middleman.** It has a "connector" that runs a WebSocket server on the phone (`ws://<phone-ip>:8765/ws`, JSON). A client on the same network can scan, connect, list sensors, set sampling rates, subscribe to sensor streams, and play audio on the earable. There is an official Python client, `open-wearables` on PyPI (`OpenEarableIPCClient`), so the Jetson can read the earable through the phone over Wi-Fi.
- **Direct BLE from the Jetson** is possible in principle (standard GATT, packet formats in the `protocol` repo, parser in `open-earable-python`), but we found no ready Python BLE client. It means more work.
- The phone app is a Flutter project with Android and iOS targets, so either phone type should work (VERIFY that a ready-made build is installable for our phone).
- `open-earable-python` also parses recordings (`.oe` files) into pandas DataFrames. Useful for offline signal work.

**Audio through the phone relay:** the WebSocket API has `store_sound` (audio bytes, base64) and `play_sound`. Checked in the app source (2026-12-05, `open_wearable/lib/models/connectors/websocket_audio_playback_service.dart`): the **phone app** keeps the sound in memory and plays it with its own media player, on the phone's current audio output; the earable does not play it by itself. So it is heard in the ear only if the phone sends its media audio to the earphone over Bluetooth (LE Audio), otherwise on the phone speaker. Codec names are flutter_sound style: WAV is `pcm16wav` (`wav` is rejected; without a codec the app saves a `.bin` file). A new `play_sound` stops the current one; there is no stop call. Our implementation: `voice/earphone.py`, `AUDIO_OUTPUT=earphone|both`.

## 4. Feature feasibility

| Feature | Needs | Feasibility | Main risk |
|---|---|---|---|
| Hub gets live data from the earable | OpenEarable, phone relay over Wi-Fi (D-008) | Medium to high: works on a laptop (T-02) | Stream dropouts (T-21). Direct BLE is a later option |
| Voice output (on-device TTS: Piper, espeak fallback) | Speaker, Jetson CPU/GPU | High | Speaker connection, voice quality |
| Stress detection | PPG heart rate, IMU, skin temp | Medium to low for real accuracy. High for a demo with a baseline and threshold | PPG is noisy when the person moves. Skin temperature changes slowly |
| Calming message | Stress trigger, message templates (or a local LLM), on-device TTS | High once the trigger works | Wording and tone, not tech |
| Fall detection | OAK-D Lite, pose or depth model | Medium to high | False alarms. Needs a clear camera view and a staged demo |
| "What do you see?" | OAK-D detector labels read out by a template. A local vision-language model or an API only if we have one | High for labels, low to medium for full descriptions | A local model may be too slow on the Jetson |
| Voice question from the person | Mic or earable mic, speech to text | Medium | Mic hardware (risk 3). Earable mic could replace it |
| Zone-level location (near / far) | BLE signal strength | Medium for near/far. Low for rooms | Signal strength is noisy and body-dependent |
| Spoken directions | Location plus head direction | Low | Needs good location first. Probably out of scope |
| Audio into the earphone | Phone relay `store_sound` / `play_sound` (section 3, D-009): the phone app plays it on the phone's media output, so the phone must route media audio to the earphone (LE Audio) | Medium, built, untested on the device (T-16) | Whether the phone routes media to the earphone; latency on venue Wi-Fi. Keep the station speaker as the default |

## 5. Risks and conflicts to solve early

1. **Display connection.** The Jetson Orin Nano dev kit outputs video over DisplayPort, not HDMI. The Waveshare screen is HDMI. We likely need an active DisplayPort to HDMI adapter (VERIFY, ask the hardware desk).
2. **Powering the Jetson.** The dev kit expects 9-19 V on its barrel jack, 5 A max. A USB-C powerbank does not do that by itself, and the USB-C port on the board is for data. We likely need a USB-C PD to barrel trigger cable set to 19 V, or a wall supply. Check what the desk can give us. The same powerbank can still power the LCD and other USB items.
3. **Microphone.** If the SEN0487 has an analog output, the Jetson cannot read it (no analog input). It would need an ADC, for example a Pico 2 W reading it and sending data over USB. If it is not usable, use a USB mic if one is available, or the earable microphones (VERIFY).
4. **Speaker connection.** The Jetson dev kit has no plain headphone jack. Use USB audio, Bluetooth, or a USB sound adapter, depending on what the Hama speaker supports.
5. **Bluetooth on the Jetson.** Only needed for direct BLE to the earable. With the phone relay (section 3) the Jetson needs only Wi-Fi. If we go direct and Bluetooth is flaky, a Pico 2 W can act as a BLE node.
6. **Setup time.** Flashing JetPack, installing DepthAI and getting the BLE library working can take hours. Start now, in parallel with design work.

## 6. Recommended scope

**Must have (the demo works with only this):**

- Earable data reaches the Jetson through the phone relay (D-008; works on a laptop since T-02).
- Simple stress rule: heart rate well above the person's own resting baseline, while motion is low.
- Hub picks a calming message from templates (or a local model), Piper speaks it through the station speaker.
- Small status screen showing live values and the current state.

**Stretch 1, camera safety (if the loop works by Saturday):**

- OAK-D Lite fall detection, staged live in the demo.
- "What do you see?" by button or keyword: read out the OAK-D detector labels with a spoken template (D-007). A vision model only if one runs on the Jetson (T-19).

**Stretch 2, location (only if time is left):**

- Near / far zone from BLE signal strength, with a spoken message when the person leaves the zone. No exact distance, no turn-by-turn directions.

**Out of scope unless something changes:**

- Spoken directions with head direction.
- Audio into the earphone over LE Audio.
- Anything needing the hardware we do not have yet (Pi 5, Arduino UNO Q, Nano ESP32).

## 7. Smoke tests, in this order

Tick each when done and note the result. A failure on an early item changes the scope.

- [x] OpenEarable powers on, shows its sensors in the official phone app (T-02)
- [x] Phone app WebSocket connector on, Jetson (or laptop) reads PPG and IMU through `open-wearables` over Wi-Fi (laptop, T-02; Jetson still to do)
- [ ] `store_sound` and `play_sound` play a test sound in the earable
- [ ] Pose detection (OAK-D), Piper and the status screen run together for 10 minutes, watch load with `tegrastats`
- [ ] Jetson boots JetPack from the microSD
- [ ] Display works (adapter needed?)
- [ ] Jetson powered from our supply (cable needed?)
- [ ] Jetson sees Bluetooth (`bluetoothctl`) and Wi-Fi
- [ ] Optional, direct BLE (later): Jetson connects to the OpenEarable over BLE and prints PPG and IMU values (the firmware sends no heart rate)
- [ ] Speaker plays sound from the Jetson
- [ ] Piper text to speech plays through the speaker (espeak as fallback)
- [ ] OAK-D Lite streams video and depth
- [ ] Microphone records usable audio (or we decide to drop voice input)
- [ ] BNO055 reads over I2C (low priority)

## 8. Decisions needed from us

| Question | Options | Decide by |
|---|---|---|
| Data path from earable | Phone app WebSocket relay (documented, Python client exists) or direct BLE (more work) | Relay works (T-02); D-008 is accepted after T-16 |
| Which phone, and its network | Android or iOS; phone hotspot or venue Wi-Fi (venue Wi-Fi may block device-to-device traffic) | Now |
| Emergency call | See section 9 | After the first loop works |
| Voice input | Station mic, earable mic, or none | After mic test |
| Stretch feature | Camera safety first, or location first | When the calming loop works |
| Raspberry Pi 5 | Skip it, or collect it if confirmed | Now: probably skip |

## 9. Answers to our whiteboard questions

**Can we connect the earable to the Jetson directly, or do we need the phone in the middle?**
Use the phone as the middleman for the first version. The app's WebSocket connector and the `open-wearables` Python client are documented and made for this, so the Jetson only needs Wi-Fi. Both devices must be on the same network. The simplest setup is the phone's hotspot with the Jetson joined to it, because venue Wi-Fi often blocks traffic between devices. Direct BLE from the Jetson stays a later option. It needs the Jetson's Bluetooth to work and our own client code. A side benefit of the phone path: the same connection plays our voice in the earphone.

**Can we run OAK-D pose detection and local TTS in parallel with the screen on the Jetson?**
Very likely yes. Pose models run on the OAK-D's own processor, so the Jetson only receives results. Piper runs on the CPU, and only while it speaks. The screen is a light status page. Keep spoken sentences as templates and pre-generate their audio at startup, so nothing heavy runs at the moment of an alert. Avoid a large local language model at the same time. Confirm with the 10-minute load test in section 7 (watch RAM and CPU).

**Can we add an emergency call on the screen through the middleman phone?**
Not through the OpenEarable app: its API has no calling. Options, from easiest to hardest:
1. Demo version: the "Call" button shows a simulated call screen and sends an alert (push message or chat bot) to a teammate's phone. Needs internet.
2. Android only: an automation app on the phone that places a call when it receives a local HTTP request from the Jetson (VERIFY it works with our phone).
3. iOS: apps cannot place a call without the user tapping, so use option 1.

Decide this after the first loop works. For the pitch, option 1 is enough.
