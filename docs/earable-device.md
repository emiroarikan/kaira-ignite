# OpenEarable 2: our device and measured data

Status: measured on 2026-12-04 with our own earphone through the phone relay (T-02). Firmware details from the OpenEarable repos are in `docs/hardware-scope.md` section 3. Signal processing is in `docs/earable-signal-processing.md`.

## 1. Device

| Item | Value |
|---|---|
| Name | `OpenEarable-5F99` |
| Device ID (BLE address) | `44:23:92:9E:F9:38` |
| Type | `OpenEarableV2` (kit 2.0.1, prototype, non-medical use only) |
| Phone | Android, OpenWearables app, Network Connector on |
| Connection | Earphone --BLE--> phone app --Wi-Fi WebSocket--> laptop or Jetson (D-008) |
| URL | `ws://<phone-ip>:8765/ws`. Port **8765**. The phone IP changes between hotspot sessions, so read it from the app each time |

Capabilities the app reports: SensorManager, SensorConfigurationManager, DeviceIdentifier, DeviceFirmwareVersion, DeviceHardwareVersion, RgbLed, StatusLed, BatteryLevelStatus, BatteryLevelStatusService, BatteryHealthStatusService, BatteryEnergyStatusService, AudioModeManager, MicrophoneManager, EdgeRecorderManager, ButtonManager, StereoDevice, SystemDevice, TimeSynchronizable.

## 2. Sensors

| Sensor ID | Kind | Axes | Units | Our channel names |
|---|---|---|---|---|
| `accelerometer_0` | Accelerometer (IMU) | X, Y, Z | m/s² (calibrated, magnitude about 9.8 at rest) | `acc.x/y/z` |
| `gyroscope_1` | Gyroscope (IMU) | X, Y, Z | deg/s | `gyro.x/y/z` |
| `magnetometer_2` | Magnetometer (IMU) | X, Y, Z | µT | `mag.x/y/z` |
| `photoplethysmography_3` | PPG | RED, IR, GREEN, AMBIENT | ADC counts | `ppg.red/ir/green/ambient` |
| `optical_temperature_sensor_4` | Optical (IR) temperature | Temperature | °C | `optical_temp` |
| `temperature_sensor_5` | Temperature (barometer chip) | Temperature | °C | not used |
| `barometer_6` | Ear canal pressure | Pressure | Pa | not used |
| `accelerometer_7` | Bone-conduction accelerometer | X, Y, Z | LSB (raw) | not used |

The firmware sends **no heart rate**. We compute it from raw PPG.

## 3. Sensor configuration

All sensors are **off** by default and send nothing until configured. Set one with `wearable.actions.set_sensor_configuration(name, key)` in the `open-wearables` client. Keys look like `"50.0 stream"`. The modes are `off`, `record` (to the earphone's SD card), `stream` and `stream&record`.

| Configuration name | Rates with `stream` (Hz) | Record-only rates (Hz) | Demo setting |
|---|---|---|---|
| `9-Axis IMU` (acc, gyro, mag together) | 25, 50, 100 | 200, 400, 800 | `50.0 stream` |
| `Pulse Oximeter` (PPG) | 8, 16, 25, 32, 50, 64, 84, 100, 128, 200, 256, 400, 512 | 1024, 2048, 4096 | `50.0 stream` |
| `Skin Temperature Sensor` (optical temp) | 1, 2, 4, 8, 16, 32, 64 | | `4.0 stream` |
| `Ear Canal Pressure Sensor` (barometer) | 25, 50, 100, 200 | | off |
| `Bone Conduction Accelerometer` | 25, 50, 100, 200, 400, 800 | 1600, 3200, 6400 | off |
| `Microphones` | none | 2000 to 48000 | off |

`python earable/probe.py record <url>` applies the demo settings.

## 4. Data format

Each `sensor_values` stream event carries `data` like this:

```json
{"timestamp": 1796424385615428, "values": [58068.0, 57894.0, 33790.0, 209.0], "value_strings": ["58068.0", "57894.0", "33790.0", "209.0"]}
```

- `timestamp` is in **microseconds** from the device clock. It is not synchronized with the receiving computer.
- `values` follow the axis order in section 2. One event is one sample, not a block.

`probe.py` writes one line per event: `{"rx": <receiver Unix time>, "sensor": "<sensor id>", "data": {...}}`.

## 5. Measured streams

Two recordings, earphone in the ear, wearer seated.

| Stream | Configured | Measured | Bytes per event (JSON) | Load |
|---|---|---|---|---|
| PPG | 50 Hz | 50.1 to 50.2 Hz, 20 ms interval, no gaps while running | 140 B | 6.9 KB/s |
| Accelerometer | 50 Hz | 49.5 Hz, 20 ms interval | 185 B | 9.0 KB/s |
| Gyroscope | 50 Hz | 49.5 Hz | 156 B | 7.6 KB/s |
| Magnetometer | 50 Hz | 49.5 Hz | 181 B | 8.8 KB/s |
| Optical temperature | 4 Hz | 4.0 Hz, 250 ms interval | 102 B | 0.4 KB/s |
| **Total** | | | | **about 33 KB/s (0.26 Mbit/s)** |

Bandwidth is not a risk. End-to-end latency is **not measured** (the device and receiver clocks are not synchronized).

### Heart rate at rest (60 s recording)

| Method | Result |
|---|---|
| `EarableProcessor` | 71.5 bpm, quality 0.98, motion level 0.03 |
| Spectral estimate, green PPG (two 15 s windows) | 74.7, 71.8 bpm |
| Spectral estimate, red PPG | 73.2, 72.5 bpm |
| Spectral estimate, IR PPG | 73.6, **45.8** bpm (one bad window, the pipeline did not pick it) |

Typical raw levels: red about 104,000, IR about 82,000, green about 30,000, ambient about 190 ADC counts. Green AC/DC about 5%. Optical temperature about 32 °C in the ear.

Fed second by second (`tests/test_earable.py`), the pipeline reports HR from the 10th second on: 76 falling to 71 bpm. It refused 3 of 17 windows (quality capped at 0.2) instead of reporting a doubtful value.

**Not checked against a reference yet** (watch, the app's heart screen or counting the pulse).

## 6. Known problems

- **The stream drops.** In the 60 s recording all streams stopped together at 27.6 s. The IMU came back after 8.4 s and ran to 47 s; PPG and temperature never came back. The first 15 s recording was clean. Cause unknown: a BLE drop, or the phone app going to the background or the screen locking. Tracked as T-21.
- **We have no multi-minute recording yet.** Needed for respiration (30 s window), for tuning and for the dropout rate.
  Update 2026-12-05: a 5 min hotspot run ran without a drop (section 8), with the phone screen on and the app in front. Raw data of that run was not saved.
- **The phone IP changes** with each hotspot session. Use an env var for the URL, never a constant.
- **The heart rate depends strongly on the earphone fit** (section 8). In one 3 min run at rest, on the same network and code, the pipeline gave a heart rate in only 20% of seconds: a slow wave of about 42 to 50 per minute dominated all PPG colours, so the frequency estimate and the beat count disagreed and the pipeline refused (quality 0.20). The next run, earphone pushed in firmly, gave 99%. That recording was deleted; the finding stays for a pipeline follow-up to T-14 (ignore spectral peaks at the low band edge, prefer the green beat count).

## 7. Recordings

Raw recordings live in `data/` (gitignored, AGENTS.md rule 11):

- `data/earable_stream_test.jsonl`: 15 s, clean.
- `data/earable_hr_60s.jsonl`: 60 s requested, 27.6 s of PPG.

Recorded on 2026-12-05 with `python -m earable.record_live` (the hub's own reader, T-23; format in its docstring). Only runs where the test steps were followed are kept:

| Files (`data/`) | Network | What was done | Result |
|---|---|---|---|
| `eduroam_rest_2min_{raw.jsonl,features.csv,ping.txt}` | eduroam, phone and laptop | 02:03, seated at rest, earphone in, nothing touched | Connected after 23 s (first try timed out). Heart rate in 99% of seconds after warm-up, 62 to 69 bpm, quality 0.99. 0 samples lost |
| `eduroam_dropout_{raw.jsonl,features.csv,ping.txt}` | eduroam | 02:12:00 to 02:14:50. Earphone out 02:12:45 to 02:13:00; laptop Wi-Fi off 02:13:30 to 02:13:45 | See section 8 |
| `hotspot_rest_5min_screen_hr.txt` | phone hotspot | 01:16, 5 min seated at rest, nothing touched | Screen heart rate per second and the hub log only, no raw samples. No drop in 5 min; heart rate on 79% of seconds, 65 to 78 bpm |

`*_ping.txt` is a ping to the phone once per second during the run, with a Unix time in front of each line.

The committed test fixture `tests/fixtures/earable_rest_{ppg,acc}.csv` (80 KB) is the first 25 s of the 60 s recording, PPG and accelerometer only.

## 8. Live tests of the hub reader (T-23)

`earable/phone_ws.py` (`PhoneEarable`) on a MacBook, OpenEarable-5F99, Android phone with the OpenWearables relay. Same results through `python -m hub --mock --phone <url>`.

| Test | Result |
|---|---|
| 5 min at rest, phone hotspot | No disconnect. Screen heart rate 65 to 78 bpm, shown in 79% of seconds; the gaps were pipeline refusals at rest, not data loss |
| 2 min at rest, eduroam | 0 samples lost, heart rate in 99% of seconds (section 7) |
| Slow first connect, eduroam | First connect timed out after 10 s (ping 0.4 to 1.8 s while the phone's Wi-Fi woke up); the 2 s retry connected by itself |
| Earphone out for 15 s | Heart rate gone within seconds (quality 0.20, never a wrong value), back 9 s after reinserting. Quality does not drop to 0, the pipeline only sees "no reliable pulse" |
| Laptop Wi-Fi off for 15 s | Data stopped; no heart rate after 3 s; watchdog reconnect at 5 s; "network unreachable" retries every 2 s while the laptop rejoined eduroam; streaming again by itself 36 s after the cut (15 s off plus about 20 s to rejoin). Samples during the outage are lost, the relay does not buffer |

Network notes:

- **eduroam works** if both devices are on it: the relay was reachable (no client isolation). Data delay median 0.05 s, 95% under 0.19 s, in a good run. In another run the samples came in bursts with up to 3.8 s of nothing, then a catch-up (no loss). Ping loses about 11% even while the stream loses nothing (TCP resends).
- **Phone hotspot** works locally even when its cellular internet is poor, but then the laptop has no internet. Recording needs no internet: run `record_live` or `probe.py record` in a terminal, analyse later on another network.
- **For the demo**, start the hub a minute early: the first connect can take up to about 25 s, the first heart rate about 10 s more. Push the earphone in firmly and check that a heart rate shows within 20 s.
