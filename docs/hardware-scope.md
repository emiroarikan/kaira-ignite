# Hardware and scope

What we hold, what each part can do for the Personal Companion idea, and what we should therefore build.

> Voice is on-device (DECISIONS.md D-007); there is no ElevenLabs key.
>
> Written from general knowledge of these products, not from datasheets. Anything marked **VERIFY** must be checked on the real hardware before we rely on it. See the smoke-test list at the end.

Related: [README](../README.md) (idea, architecture, plan).

## 1. Short version

- **Compute is strong.** The Jetson Orin Nano can run vision models and a Python hub with room to spare. A Raspberry Pi is not needed for the core demo.
- **The OAK-D Lite is the best asset for safety.** It runs neural networks on the camera itself and gives depth, so fall detection and "describe the scene" are realistic.
- **The OpenEarable is the highest-risk part.** Everything about stress and guidance depends on getting a live data stream out of it. Test this first.
- **Three things in the kit will not work out of the box:** display connection, power for the Jetson, and the microphone. See section 4.
- **Recommended scope:** one solid end-to-end loop (calming), plus one stretch feature (camera safety). Drop BLE guidance to "zone-level, only if time allows".

## 2. Inventory and what each part gives us

| Item | What it gives us | Use in project | Notes |
|---|---|---|---|
| OpenEarable 2 | Heart rate / PPG, skin temperature, 9-axis IMU, bone-conduction accelerometer, two mics, speaker, BLE (supports LE Audio). VERIFY exact sensor list on our unit | Stress signals, head motion, BLE signal strength for zones | Streams over BLE. Official app and open-source libraries exist (VERIFY which one gives us raw data fastest). Prototype, non-medical use only |
| Jetson Orin Nano Dev Kit | GPU compute, USB, DisplayPort, 40-pin GPIO, I2C, Wi-Fi and Bluetooth card (VERIFY it is fitted) | The hub. Runs BLE client, camera pipeline, decision logic, on-device voice, optional API calls | Needs JetPack flashed to the microSD. Plan time for setup |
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

## 3. Feature feasibility

| Feature | Needs | Feasibility | Main risk |
|---|---|---|---|
| Hub gets live data from the earable | OpenEarable, Jetson BLE | Medium. Depends on the data path | Getting a stable BLE stream, or having to go through a phone |
| Voice output (on-device TTS: Piper, espeak fallback) | Speaker, Jetson CPU/GPU | High | Speaker connection, voice quality |
| Stress detection | PPG heart rate, IMU, skin temp | Medium to low for real accuracy. High for a demo with a baseline and threshold | PPG is noisy when the person moves. Skin temperature changes slowly |
| Calming message | Stress trigger, message templates (or a local LLM), on-device TTS | High once the trigger works | Wording and tone, not tech |
| Fall detection | OAK-D Lite, pose or depth model | Medium to high | False alarms. Needs a clear camera view and a staged demo |
| "What do you see?" | OAK-D detector labels read out by a template. A local vision-language model or an API only if we have one | High for labels, low to medium for full descriptions | A local model may be too slow on the Jetson |
| Voice question from the person | Mic or earable mic, speech to text | Medium | Mic hardware (risk 3). Earable mic could replace it |
| Zone-level location (near / far) | BLE signal strength | Medium for near/far. Low for rooms | Signal strength is noisy and body-dependent |
| Spoken directions | Location plus head direction | Low | Needs good location first. Probably out of scope |
| Audio into the earphone | LE Audio on an Android phone | Low to medium | Extra phone setup. Keep the station speaker as the default |

## 4. Risks and conflicts to solve early

1. **Display connection.** The Jetson Orin Nano dev kit outputs video over DisplayPort, not HDMI. The Waveshare screen is HDMI. We likely need an active DisplayPort to HDMI adapter (VERIFY, ask the hardware desk).
2. **Powering the Jetson.** The dev kit expects 9-19 V on its barrel jack, 5 A max. A USB-C powerbank does not do that by itself, and the USB-C port on the board is for data. We likely need a USB-C PD to barrel trigger cable set to 19 V, or a wall supply. Check what the desk can give us. The same powerbank can still power the LCD and other USB items.
3. **Microphone.** If the SEN0487 has an analog output, the Jetson cannot read it (no analog input). It would need an ADC, for example a Pico 2 W reading it and sending data over USB. If it is not usable, use a USB mic if one is available, or the earable microphones (VERIFY).
4. **Speaker connection.** The Jetson dev kit has no plain headphone jack. Use USB audio, Bluetooth, or a USB sound adapter, depending on what the Hama speaker supports.
5. **Bluetooth on the Jetson.** We need it for the earable. If the Wi-Fi card is missing or Bluetooth is flaky, we fall back to a phone app as relay or a Pico 2 W as BLE node.
6. **Setup time.** Flashing JetPack, installing DepthAI and getting the BLE library working can take hours. Start now, in parallel with design work.

## 5. Recommended scope

**Must have (the demo works with only this):**

- Earable data reaches the Jetson over BLE.
- Simple stress rule: heart rate well above the person's own resting baseline, while motion is low.
- Hub picks a calming message from templates (or a local model), Piper speaks it through the station speaker.
- Small status screen showing live values and the current state.

**Stretch 1, camera safety (if the loop works by Saturday):**

- OAK-D Lite fall detection, staged live in the demo.
- "What do you see?" by button or keyword: grab a frame, send it to a vision model, speak the answer.

**Stretch 2, location (only if time is left):**

- Near / far zone from BLE signal strength, with a spoken message when the person leaves the zone. No exact distance, no turn-by-turn directions.

**Out of scope unless something changes:**

- Spoken directions with head direction.
- Audio into the earphone over LE Audio.
- Anything needing the hardware we do not have yet (Pi 5, Arduino UNO Q, Nano ESP32).

## 6. Smoke tests, in this order

Tick each when done and note the result. A failure on an early item changes the scope.

- [ ] OpenEarable powers on, shows its sensors in the official app or web tool
- [ ] Jetson boots JetPack from the microSD
- [ ] Display works (adapter needed?)
- [ ] Jetson powered from our supply (cable needed?)
- [ ] Jetson sees Bluetooth (`bluetoothctl`) and Wi-Fi
- [ ] Jetson connects to the OpenEarable over BLE and prints heart rate and IMU values
- [ ] Speaker plays sound from the Jetson
- [ ] Piper text to speech plays through the speaker (espeak as fallback)
- [ ] OAK-D Lite streams video and depth
- [ ] Microphone records usable audio (or we decide to drop voice input)
- [ ] BNO055 reads over I2C (low priority)

## 7. Decisions needed from us

| Question | Options | Decide by |
|---|---|---|
| Data path from earable | Direct BLE to Jetson, or via phone | After smoke test 6 |
| Voice input | Station mic, earable mic, or none | After mic test |
| Stretch feature | Camera safety first, or location first | When the calming loop works |
| Raspberry Pi 5 | Skip it, or collect it if confirmed | Now: probably skip |
