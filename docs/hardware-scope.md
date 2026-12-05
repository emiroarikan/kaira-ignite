# Hardware and what it does for us

What we hold and what each part does in the station. The early scope and risk research is in git history (before 2026-12-05); decisions D-008, D-011, D-019 and D-020 replaced most of it.

## Parts

| Item | Role now | Notes |
|---|---|---|
| OpenEarable 2 | Worn sensor: PPG, 9-axis IMU, skin temperature | Streams over BLE to the phone app. No heart rate on the device; we compute it from raw PPG (`docs/earable-device.md`). Prototype, non-medical use only |
| Android phone | Relay for the earphone (D-008) and the station's microphone (D-019) | Phone hotspot is the station's network. No LE Audio, so speech does not go to the earphone (D-020) |
| Jetson Orin Nano Dev Kit | The hub | JetPack 6.2.1, Python 3.10. Wall adapter 19 V, DC barrel. A USB-C powerbank does not power it by itself |
| OAK-D Lite | Person and object detection, stereo depth, fall detection | Runs the detector on the camera. Links at USB 2 in the Jetson's USB-C port; a C→A adapter into USB-A gives USB 3 |
| Waveshare 7" LCD (H) | The station screen, 1024x600, touch over USB | Jetson DisplayPort → active DP→HDMI cable (D-011) |
| Hama Stereo Speaker E80 | The station's voice | 3.5 mm plug into the screen's headphone jack (audio over DP→HDMI), USB-A only for power |
| WowRobo 2 MP USB camera | Unused backup (D-014); idea for T-37 | |
| DFRobot SEN0487 mic | Unused: analog, the Jetson has no analog input. The phone is the microphone | |
| Boardoza BNO055 IMU | Unused | |
| 64 GB microSD, powerbank 20000 PD65W, USB-C cable 3 m, breadboard and jumpers | Storage and bench use | The 3 m cable is USB 2 only; do not use it for the OAK |

Not in hand: Raspberry Pi 5, Arduino UNO Q, Arduino Nano ESP32. Raspberry Pi Pico 2 W is available any time.

## OpenEarable data path

The phone app runs a WebSocket server (`ws://<phone-ip>:8765/ws`); the Jetson reads it with the `open-wearables` client (`earable/phone_ws.py`). Both devices must be on one network; the phone's hotspot is the safe choice, venue Wi-Fi may block device-to-device traffic. Direct BLE from the Jetson has no ready client and was not built. Sensor channels, rates and measured streams: `docs/earable-device.md`.

**Audio through the relay.** The API has `store_sound` and `play_sound`. The phone app plays the sound with its own media player on the phone's current output (source: `open_wearable/lib/models/connectors/websocket_audio_playback_service.dart`, checked 2026-12-05), so it reaches the earphone only if the phone routes media audio to it over LE Audio. Our phone cannot (D-020). `voice/earphone.py` and `AUDIO_OUTPUT=earphone|both` stay in the code, off by default, untried on a real earphone. WAV is codec `pcm16wav`; a new `play_sound` stops the current one; there is no stop call.

## Still open

- 19 V supply for the demo table (T-01).
- Stress thresholds on real exercise, and the fall detectors on a real fall (T-05, T-07, T-15).
- Load of OAK, voice and screen together (T-17).

## Emergency call

The OpenEarable app has no calling API. The station sends an alert through an n8n webhook to a teammate's phone (D-016, `docs/alerts-and-cloud-voice.md`); the call screen says the call is simulated. An Android automation app that places a real call on a local HTTP request would also work (untested); iOS cannot place a call without a tap.
