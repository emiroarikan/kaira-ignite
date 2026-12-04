# Demo setup schematic

The Jetson Orin Nano should have enough compute and bandwidth for one OAK‑D Lite person detector, OpenEarable heart rate and motion, the touchscreen, and local Piper speech. Run inference on the camera and send detection metadata to the Jetson. The estimate assumes one camera and fixed prompts. The actual BLE link, USB power, and end-to-end latency need a bench run.

```mermaid
flowchart TD
    P["19 V wall adapter"] -->|"DC barrel"| H
    E["OpenEarable 2.0.1"] -->|"BLE GATT"| A["earable / Jetson<br/>Decode → motion + quality → heart rate"]
    O["OAK-D Lite<br/>RGB → person detector"] -->|"USB 3, detections only"| V["vision / Jetson<br/>Track box → verify fall over time"]
    A -->|"EarableSample / EarableFeatures"| H["hub / Jetson<br/>Serialized event handling<br/>Fall takes priority over calming and zone prompts"]
    V -->|"FallEvent"| H
    H -->|"UiState"| U["ui → DP-to-HDMI → Waveshare 1024×600"]
    U -->|"USB touch → I'm okay"| H
    H -->|"SpeakRequest"| T["voice → Piper WAV → playback"]
    T -->|"HDMI audio → LCD 3.5 mm out"| S["Hama E80<br/>Separate 5 V USB-A power"]
```

## Wire and configure

| Device | Connection and first check |
|---|---|
| Jetson | Use the kit's **19 V wall adapter → DC barrel**. Boot the existing JetPack or the agreed image on the team's microSD. Record `cat /etc/nv_tegra_release`, `python3 --version` and `sudo nvpmodel -q`. |
| Waveshare LCD (H), SKU 13857 | Jetson **DisplayPort → DP-to-HDMI adapter/cable → LCD HDMI**. Use an audio-capable adapter for the speaker path. Connect the LCD's USB touch port to a Jetson USB-A host port. If it flickers, use a separate 5 V/2 A supply at the LCD's DC input. Set 1024×600 and tap the corners and the acknowledgment button. |
| Hama E80 | Connect its USB-A plug to 5 V USB power and its 3.5 mm plug to the LCD audio output. Select the HDMI/DisplayPort audio sink in Ubuntu and play a WAV. If the sink fails through the adapter, use a USB audio DAC and connect the 3.5 mm plug there. Test Piper with a local voice model before the demo. |
| OAK-D Lite | Use a short **SuperSpeed USB-A → USB-C data cable**, direct to the Jetson initially. Load one RVC2-compatible person detector (for example MobileNet‑SSD, 300×300) via DepthAI. Confirm the negotiated speed with `device.getUsbSpeed()` after the pipeline starts. Apply Luxonis's Linux udev rule if access fails. If the camera resets under load, try a powered USB 3 hub. Keep the 3 m USB 2 cable for low-speed devices. |
| OpenEarable 2.0.1 | Check that the OpenWearables app shows live HR and motion, then disconnect it. On the Jetson, confirm the adapter with `bluetoothctl list`, then scan and connect as BLE central via BlueZ/Bleak. Read the device/firmware version, discover characteristics, enable the streams via the matching v2 configuration, and subscribe to notifications. Start with device-reported HR if exposed and accelerometer/gyro at a supported rate near 25–50 Hz. Verify delivered channels and cadence before adding raw PPG. The official Python package's live IPC example requires a WebSocket server. A phone or laptop relay needs its own tested forwarding path. |

[NVIDIA ports and adapters](https://docs.nvidia.com/jetson/orin-nano-devkit/user-guide/hardware_layout.html) · [NVIDIA setup](https://docs.nvidia.com/jetson/orin-nano-devkit/user-guide/quick_start.html) · [Waveshare LCD manual](https://files.waveshare.com/upload/5/58/7inch_HDMI_LCD_%28H%29_User_Manual.pdf) · [Hama E80](https://www.hama.com/de/de/pc-lautsprecher-e-80-00057139) · [Luxonis USB setup](https://docs.luxonis.com/hardware/platform/deploy/usb-deployment-guide) · [Luxonis MobileNet example](https://docs.luxonis.com/software/depthai/examples/object_tracker) · [OpenEarable v2 protocol](https://github.com/OpenEarable/protocol) · [OpenWearables app](https://github.com/OpenEarable/app) · [Python IPC example](https://github.com/OpenEarable/open-earable-python#ipc-websocket-example)

## Processing order

1. **Wearable and vision run continuously in parallel.** In `earable/`, timestamp and decode notifications, check freshness and motion/PPG quality, then publish HR. If the firmware only exposes raw PPG, use one channel first and estimate HR from pulse intervals in a rolling window. Keep temperature as slow context. In `vision/`, start with one person in full view at 15 FPS. Look for an upright-to-low transition, a wide/low box, then about 1 s of persistence. Emit one `FallEvent` per incident. Depth or IMU impact/stillness can add corroboration later.
2. **The hub handles each event serially.** Use the [existing asyncio contracts](INTERFACES.md). Establish a personal resting HR baseline, then emit `StressEvent` only for sustained HR elevation with valid, low-motion data. A staged camera fall can raise an alert immediately after its own confirmation window, independent of BLE. Suppress duplicate prompts and hold the fall state until acknowledgment.
3. **UI and audio respond in parallel.** Publish `UiState` immediately. Send an urgent, interrupting `SpeakRequest` for a fall. One voice worker owns playback. Generate the fixed prompts with Piper at startup and cache the WAVs. Keep blocking DepthAI calls, synthesis, and playback off the event loop. Bound camera queues and drop stale previews. Report stale sensor data in the UI and reconnect BLE independently.
4. **Stretch features run at lower priority.** Use smoothed RSSI with hysteresis for near/far. For scene questions, use on-demand detector labels and a fixed spoken template. If speech input is added, start with a USB mic and push-to-talk local Whisper. The SEN0487 is analog and requires an audio ADC. The BNO055 is an optional I²C bench sensor. The WowRobo camera is a UVC backup and moves inference onto the Jetson, so measure it separately. [DFRobot SEN0487 pinout](https://wiki.dfrobot.com/sen0487)

## Compute and link budget

| Path | Example payload or load |
|---|---|
| BLE | Six IMU axes × 50 Hz × 4 bytes, plus one raw PPG channel × 100 Hz × 4 bytes = **1.6 kB/s (12.8 kb/s)**. Illustrative before BLE overhead. Delivered rates, gaps, and reconnect behavior matter more than theoretical PHY speed. Device HR alone uses much less. |
| OAK → Jetson | Ten detections × 64 bytes × 15 FPS ≈ **9.6 kB/s** of detection data before serialization. Optional 640×360 RGB at 15 FPS uses **10.4 MB/s (83 Mb/s)** uncompressed. Full 1080p RGB at 30 FPS uses **187 MB/s (1.49 Gb/s)**. Use metadata for the live demo and enable preview for setup. |
| Jetson | The OAK's RVC2 runs the detector. Jetson CPU handles BLE parsing, rolling windows, rule evaluation, UI and Piper, with cached prompts making playback cheap. Mono 22.05 kHz, 16-bit PCM is **44.1 kB/s**. Display video has its own DP link. Treat continuous Whisper and a local vision-language model as separate workloads to benchmark. |

[Luxonis RVC2 specs and model benchmarks](https://docs.luxonis.com/hardware/platform/rvc/rvc2) · [OpenEarable streaming capabilities](https://open-earable.teco.edu/) · [Piper CLI](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md)

## Bring-up order and acceptance

1. In parallel, validate OpenEarable in the app, boot the Jetson on wall power, and bench-test OAK detection on a host. On the Jetson, verify screen, touch and one Piper WAV through the Hama before integrating.
2. Run **mock wearable → hub → UI and voice**, then switch to live BLE. Once calming works, add **OAK → fall rule → hub**. Confirm that an alert interrupts a playing calming prompt and that touch acknowledgment clears the fall state.
3. Run all live paths for 10 minutes with `tegrastats --interval 1000`. Record CPU/RAM/temperature, delivered camera FPS and BLE gaps, and time from hub fall decision to audible speech. Initial demo targets are **≥15 FPS**, an HR update roughly every second while the signal is valid, and **≤0.5 s** from fall decision to pre-cached audio. Measure the physical motion-to-audio delay separately because it includes the fall confirmation window. [NVIDIA tegrastats](https://docs.nvidia.com/jetson/archives/r36.5/DeveloperGuide/AT/JetsonLinuxDevelopmentTools/TegrastatsUtility.html)
