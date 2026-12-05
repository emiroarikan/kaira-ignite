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

## 9. Dropout analysis from the recordings (T-21)

Analysed 2026-12-05 from `data/eduroam_dropout_*`, `data/eduroam_rest_2min_*` and the T-02 recording `data/earable_hr_60s.jsonl` (raw `rx` arrival times against the device timestamps, plus the ping files). "rx" is the laptop's arrival time, "device" the earphone's own clock.

**Two kinds of stall, only one loses data.**

| | Short stalls (bursts) | Long outage |
|---|---|---|
| Seen in | `eduroam_dropout`, first 84 s: 40 stalls of 0.5 to 1.3 s. `eduroam_rest_2min`: 1 stall of 0.5 s in 101 s | `eduroam_dropout`: one outage of 35.9 s. `earable_hr_60s` (T-02): 8.4 s on the IMU, permanent for PPG |
| Device timestamps | Continuous (20 ms steps): the samples arrive late, in a burst, none are lost | Jump by the length of the gap: the earphone kept sampling, the samples were never delivered and never replayed |
| Effect | Data delay up to 1.6 s (95% under 0.65 s) in the `eduroam_dropout` run | 1780 PPG samples lost (35.6 s at 50 Hz), exactly the gap |

**The long outage in `eduroam_dropout`.** The laptop's Wi-Fi was switched off on purpose (02:13:30, unix 1796433210).
- **Both sensors stop together.** PPG and accelerometer both stopped at rx 84.3 s (unix 1796433210.1) and both resumed at 120.2 s (1796433246.0). Only these two were recorded in this file, so gyro, magnetometer and temperature are unknown here. The device clock ran on (gap in device time 35.9 s PPG, 35.8 s accelerometer), so the earphone itself was not interrupted by this.
- **Ping.** Last reply 1796433209 (49.8 ms), timeouts from 1796433211 to 1796433243 (33 in a row), first reply 1796433244 (240 ms), then 67 to 360 ms. The data resumed 2 s after the first reply: one retry period of the reader. The laptop was back on the network 19 s later than planned (planned 02:13:45, ping back at 02:14:04); the data outage is that rejoin time, not the 15 s.
- **Reader.** Features file: quality 0 and no heart rate from 3 s after the last sample (the 3 s freshness rule), correct. The `connected` flag stayed 1 until 25.5 s after the last sample, although the watchdog fires after 5 s of silence; 9 s of `connected=0`, then streaming again. The log was not saved, so the reason is not proven; the most likely wait is closing the dead socket. Fixed by bounding the close to 2 s (commit "bound the socket close", test with a client whose close never returns). The reader is not slower to come back in this run because the network returned later than the 25 s, but a shorter outage would have waited for it.
- **After the data came back**, the first heart rate came 13 s later (a new pipeline needs a 10 s window; then 87 bpm, a rise that the brain took for stress, see `docs/earable-signal-processing.md` section 7).

**Ping loss is not data loss.** In `eduroam_rest_2min` 14 of 125 pings were lost (11%, RTT median 28 ms but up to 1.8 s) while the stream had one 0.5 s stall and lost nothing; none of the 8 ping timeouts inside the stream lined up with a stall. In `eduroam_dropout` the 6 isolated ping timeouts before the outage were all within 2 s of a data stall of 0.5 to 1.3 s, so there a ping timeout did go with a stall; with 40 stalls in 84 s that is not much evidence. The pings say little about the stream. TCP resends cover short loss; the bursts are that delay. Why the `eduroam_dropout` run had 40 stalls and the rest run only 1 on the same network is **not known** from these files.

**The T-02 stall (`earable_hr_60s`)** is a different pattern: at rx 27.4 s all five streams stopped together, the three IMU streams resumed after 8.4 s and ran to 47 s, PPG and temperature never came back. The link and the relay were therefore alive at the end, and the cause (BLE, the app, the phone screen) cannot be told from the file. What the reader does about it: its watchdog watches PPG only, so it reconnects after 5 s and sends the sensor configuration again, which is the right response to "IMU alive, PPG gone". That exact case is covered by a fake-relay test (`tests/test_earable_phone_ws.py`) but has not happened again on the real device.

**What to do (mitigations, in order of effect for the demo).**
1. **One fixed network that nobody has to rejoin.** The long outage was a Wi-Fi rejoin (about 34 s unreachable), and the 5 min phone-hotspot run had no drop at all. For the demo: phone hotspot, Jetson or laptop joined to it beforehand, phone screen on and the app in front, hotspot not set to switch itself off. Keep eduroam as the fallback only.
2. **Treat a gap as lost, not as late.** The relay does not buffer and the earphone does not replay (device clock jumps, samples never come). The reader already starts a fresh pipeline after a reconnect. Expect gap length plus about 13 s until the heart rate is back, so a demo cut-away should allow 20 s.
3. **Reader timing** (as implemented): watchdog 5 s, retry 2 s, close bounded to 2 s. Recovery then costs the outage plus up to 2 s plus the first connect time. Do not lower the 3 s heart-rate freshness below 2 s: arrival bursts of up to 1.3 s were seen with no loss.
4. **Show the person that data is missing.** The hub only drops the heart rate after 10 s (`stale_s` in the brain); there is no "earphone not connected" state on the screen, and the IMU fall detector is blind during an outage. Worth a line on the screen (hub task, not written).
5. **Phone settings to test (not tested):** battery optimisation off for the OpenWearables app, screen kept on or screen lock timeout long, Wi-Fi "keep on during sleep" / high-performance Wi-Fi mode, and the app's relay port reachable after the phone's screen turns off. T-21 still needs a 5 min run with the screen locked to see whether that is what stopped the stream in T-02.
6. **If the stream must survive an outage for analysis**, record on the earphone's SD card (`stream&record`, `docs/earable-device.md` section 3) next to streaming. Not needed for the demo.

The numbers come from a short ad-hoc script over the raw files named above (arrival time against device timestamp, ping lines against stall times); `python -m earable.eval_rest` covers the heart-rate side.

## 10. Head direction from the IMU (earable/heading.py)

The phone reader now also subscribes the gyroscope and magnetometer of the 9-axis IMU (they stream with `9-Axis IMU 50.0 stream`) and feeds `HeadingTracker`: yaw = gyro rate about gravity (works however the earphone sits), gyro bias learned while still. The magnetometer correction is **off** (`EARABLE_MAG_GAIN=0`): at rest the magnetometer reads about (587, 6, 2505), some 50 times Earth's field and fixed to the earphone (likely its speaker magnet), so an uncalibrated compass barely turns with the head and pulled every real turn back to zero within about 10 s (found 05 Dec, `tests/test_earable_heading.py`). Turn it back on only after a hard-iron calibration. The hub publishes it as `HeadOrientation` and aligns it to the room when the person taps the screen.

Checked: synthetic turns at random mountings (tests/test_earable_heading.py); the 60 s rest recording stays within 1-2 degrees while still. **Not checked on a real turn yet.** To check the sign: `python earable/probe.py record ws://<phone-ip>:8765/ws --seconds 30`, sit facing a wall, turn the head 90 degrees to the right and back twice, then `python -m earable.heading data/<file>.jsonl`: the yaw should go to about -90 and back. If it goes to +90, set `EARABLE_YAW_SIGN=-1` in `.env`.
