# Demo setup schematic

Wiring, data flow and link budget of the station. How to connect and test it: [RUNBOOK.md](RUNBOOK.md).

```mermaid
flowchart TD
    P["19 V wall adapter"] -->|"DC barrel"| H
    E["OpenEarable 2.0.1"] -->|"BLE"| PH["Android phone<br/>OpenWearables app relay"]
    PH -->|"Wi-Fi WebSocket :8765"| A["earable / Jetson<br/>SignalChunk → EarableProcessor → HR, motion, quality"]
    PH -->|"phone mic, https :8443"| M["voice / Jetson<br/>Scribe (cloud) or Whisper (offline)"]
    O["OAK-D Lite<br/>YOLOv6-nano on the camera, stereo depth"] -->|"USB, detections and depth"| V["vision / Jetson<br/>person, objects, fall box rule"]
    A -->|"EarableFeatures"| H["hub / Jetson<br/>Serialized event handling<br/>Fall takes priority over calming"]
    V -->|"PresenceEvent, SceneSnapshot, FallEvent"| H
    M -->|"speech text"| H
    H -->|"UiState"| U["ui → DP-to-HDMI → Waveshare 1024×600"]
    U -->|"USB touch → UiAction"| H
    H -->|"SpeakRequest"| T["voice → ElevenLabs cache or Piper → playback"]
    T -->|"HDMI audio → LCD 3.5 mm out"| S["Hama E80<br/>Separate 5 V USB-A power"]
```

## Wire and configure

| Device | Connection and first check |
|---|---|
| Jetson | 19 V wall adapter → DC barrel. Record `cat /etc/nv_tegra_release`, `python3 --version`, `sudo nvpmodel -q`. |
| Waveshare LCD (H), SKU 13857 | Jetson DisplayPort → active DP-to-HDMI cable → LCD HDMI. The LCD's USB touch port goes to a Jetson USB-A host port. If it flickers, give the LCD a separate 5 V/2 A supply. Set 1024×600 and tap the corners. |
| Hama E80 | USB-A plug to 5 V USB power, 3.5 mm plug to the LCD's headphone jack (the screen plays the HDMI audio). Select the HDMI/DisplayPort sink in Ubuntu and play a WAV. If that fails, use a USB audio DAC. On our Jetson `~/.asoundrc` defines `AUDIO_DEVICE=kaira` (direct `hw:0,3` is busy once the desktop runs). |
| OAK-D Lite | Short USB data cable, direct to the Jetson. Needs the Luxonis udev rule (`scripts/setup_jetson.sh` prints it). Check the negotiated speed with `python -m hub.doctor --deep` (`USB SUPER` is best; `HIGH` works). If the camera resets under load, try a powered USB 3 hub. |
| OpenEarable 2.0.1 | Pair it with the Android phone in the OpenWearables app, turn on Settings > Connectors > Network Connector, put phone and Jetson on one network (phone hotspot). The Jetson reads `ws://<phone-ip>:8765/ws`; `python earable/probe.py list <url>` checks it. The reader switches the sensors on (PPG and IMU at 50 Hz, temperature at 4 Hz). Details: [earable-device.md](earable-device.md). |

[NVIDIA ports and adapters](https://docs.nvidia.com/jetson/orin-nano-devkit/user-guide/hardware_layout.html) · [Waveshare LCD manual](https://files.waveshare.com/upload/5/58/7inch_HDMI_LCD_%28H%29_User_Manual.pdf) · [Hama E80](https://www.hama.com/de/de/pc-lautsprecher-e-80-00057139) · [Luxonis USB setup](https://docs.luxonis.com/hardware/platform/deploy/usb-deployment-guide) · [OpenEarable v2 protocol](https://github.com/OpenEarable/protocol) · [OpenWearables app](https://github.com/OpenEarable/app)

## Processing order

1. **Wearable and vision run in parallel.** `earable/` turns relay events into `SignalChunk`s, checks freshness, motion and PPG quality, computes heart rate from raw PPG in a 10 s rolling window and publishes `EarableFeatures` about once per second. `vision/` publishes presence, scene snapshots and one `FallEvent` per incident (a wide, low box held for about 1 s).
2. **The hub handles each event serially** ([contracts](INTERFACES.md)). It learns a resting baseline, then emits a stress event only for a sustained rise with valid, low-motion data. A camera fall raises an alert after its own confirmation window, independent of the earable. Duplicate prompts are suppressed; the fall state holds until acknowledged.
3. **UI and audio respond in parallel.** `UiState` goes out immediately; a fall sends an urgent, interrupting `SpeakRequest`. One voice worker owns playback. Fixed sentences are prebaked (`scripts/prebake_voice.py`). Blocking DepthAI calls, synthesis and playback stay off the event loop.

## Link budget

| Path | Load |
|---|---|
| Earable relay (Wi-Fi, JSON) | About **33 KB/s** with PPG, the IMU and temperature on ([earable-device.md](earable-device.md) section 5). Gaps and reconnects matter more than bandwidth (T-21). |
| OAK → Jetson | Detections and depth, a few KB/s. The `/camera` preview is drawn and encoded only while a viewer has it open. |
| Jetson | The OAK runs the detector. The CPU handles the earable stream, rules, UI, offline Whisper (if selected) and speech playback (mono 22.05 kHz 16-bit PCM is 44.1 KB/s). The combined load is not measured yet (T-17). |

## Acceptance (T-17)

Run all live paths for 10 minutes with `tegrastats --interval 1000` and note CPU, RAM, temperature, camera FPS and earable stream gaps. Targets: heart rate update about every second while the signal is valid; at most 0.5 s from fall decision to cached audio.
