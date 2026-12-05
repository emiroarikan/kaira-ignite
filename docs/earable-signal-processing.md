# Earable signal processing

Status: written 2026-12-04 from the OpenEarable repos. **Checked on one real recording** (25 s at rest, 71 to 76 bpm, see `docs/earable-device.md`). Not yet checked against a reference pulse, during motion or on a fall. Thresholds marked TUNE still need more recordings.

## 1. Which signals we use

| Signal | Channels | Rate we ask for | Used for | Why |
|---|---|---|---|---|
| PPG (MAXM86161) | `ppg.green`, `ppg.ir`, `ppg.red` | 50 Hz | HR, HRV, respiration, signal quality | The phone app's heart tracker also runs at 50 Hz. Pulse is below 3.5 Hz, so 50 Hz is plenty and keeps Wi-Fi/BLE load small. The pipeline picks the channel with the best quality at run time (the app does the same: green for display, IR for its "classic" path) |
| PPG ambient | `ppg.ambient` | 50 Hz | Optional: subtract ambient light | The app has an ambient-light canceller. Not used yet |
| IMU accelerometer (BMX160) | `acc.x/y/z` | 50 Hz | Motion level, motion cancelling for PPG, fall impact | Same 50 Hz as the app |
| IMU gyro / mag | `gyro.*`, `mag.*` | 50 Hz (comes with the accelerometer) | Not needed for the demo | The IMU is one setting, so they stream anyway. We ignore them |
| Optical temperature (MLX90632) | `optical_temp` | 4 Hz | Wear detection (temperature near 30 to 37 C means the earphone is in the ear); slow trend | Contactless IR, slow. Not a precise skin temperature |
| Bone-conduction accelerometer (BMA580) | `bone_acc.*` | off | Later: speech detection, ballistocardiography | Not needed now |
| Microphones | `mic.*` | off | Not used (privacy, bandwidth) | |

The firmware sends **no heart rate**. Everything below is computed from raw PPG and IMU.

## 2. Methods (all in `earable/features.py`)

| Step | Method | Based on |
|---|---|---|
| Band-pass | Zero-phase Butterworth, 0.5 to 4 Hz | App: band-pass 0.45 to 5.5 Hz |
| Wear detection | AC/DC ratio of the PPG (`perfusion_index`) | New |
| Motion level | Std of the acceleration magnitude, scaled 0..1 (`motion_level`) | App: motion magnitude |
| Motion cancelling | Least-squares removal of the band-passed accelerometer axes from the PPG, only when motion is above 0.05 (`remove_motion`) | App: `_MultiReferenceMotionCanceler` (simplified) |
| Spectral HR + concentration | FFT peak in 0.7 to 3.3 Hz, share of power at the peak and its second harmonic | New cross-check |
| Beat detection | Peak finding with a 0.3 s refractory time, parabolic refinement to sub-sample time (`detect_beats`) | App: MSPTD-fast detector (simpler) |
| HR | 60 / median inter-beat interval, accepted only if it agrees with the spectral HR within 10 bpm and 70% of the intervals are regular. Last 5 values weighted | App: median interval, weighted history |
| HRV | RMSSD of successive intervals over 30 s, jumps over 200 ms dropped, only at rest | App: RMSSD |
| Respiration | Baseline wander of the raw PPG, decimated to 10 Hz, spectral peak in 0.1 to 0.5 Hz, needs 30 s | New |
| Quality 0..1 | Spectral concentration mapped to 0..1, times (1 - 0.7 x motion). Capped at 0.2 if beats are irregular | New |
| Fall (T-15) | Impact over 2.5 g, then 2 s of stillness (`earable/fall.py`). `FallWatcher` runs it once per second on the last 8 s of raw accelerometer samples and the readers publish `FallEvent(source="imu")` (section 8) | New |

Kalman filtering of HR (the app uses one) is not ported. The weighted history does the smoothing for now.

## 3. Where the code runs

```
OpenEarable --BLE--> phone app (relay only) --Wi-Fi WebSocket--> Jetson: hub process
                                                                   earable/pipeline.py
                                                                   -> EarableFeatures -> hub decision
```

| Device | Does | Does not |
|---|---|---|
| OpenEarable | Samples sensors, sends raw packets | No processing, no heart rate |
| Phone (OpenWearables app) | BLE connection and WebSocket relay | We do not process there. The app's own heart tracker is a reference, not a dependency |
| **Jetson** | Runs `EarableProcessor` inside the hub (step about 1 s, a few ms of CPU per call) | |
| Laptop | Development, offline analysis of recorded data, the tests | |

Measured load: about 33 KB/s of JSON over the relay with PPG, the full IMU and temperature on (`docs/earable-device.md` section 5). Trivial for BLE and Wi-Fi.

## 4. Integration (not done yet)

1. A phone-relay reader (`earable/phone_ws.py`, the real backend of D-008) turns `sensor_values` events from the `open-wearables` client into `SignalChunk`s. **Not written yet.** The event format is now known (`docs/earable-device.md` section 4): one sample per event, `timestamp` in microseconds, `values` in axis order. The reader must switch the sensors on first (they are off by default), and must handle dropouts (T-21): reconnect, re-send the configuration, and stop reporting HR while no data arrives.
2. The hub calls `proc.push(chunk)` for each chunk and `proc.compute()` about once per second, and gives the `EarableFeatures` to the stress logic (T-05). The hub must ignore HR when `quality < 0.3` or `motion_level` is high; the processor already returns `hr_bpm=None` then.
3. A `mock` backend can replay `tests/fixtures/earable_rest_*.csv` (real data).

## 5. Open points

Answered by the real data:

- Accelerometer units are m/s², calibrated (magnitude about 9.8 at rest). `fall.py` normalizes by the median magnitude, so it works.
- PPG streams at a stable 50 Hz while the link is up. At rest, the motion level is 0.03, below the 0.05 cancelling threshold.
- `min_perfusion=1e-4` is far below the real green AC/DC (about 5%), so it does not block a worn earphone.

Still open:

- Reference check: compare our HR with a watch, the app's heart screen or a counted pulse.
- Which PPG channel works best in the ear. Green and red agreed at rest; IR had one bad window. Check that the choice does not flip often.
- Behaviour during motion (walking, nodding) and on a simulated fall. Needs new recordings.
- Wear detection on real data: earphone out of the ear versus in the ear.
- Respiration needs a 30 s window without a dropout.
- HRV from 50 Hz PPG is only a rough trend, and it is only valid at rest. Do not use it for the demo decision.

## 6. Dependencies

`numpy`, `scipy` and `open-wearables` are in `requirements.txt`. `open-wearables` also pulls in `pandas`, `ipython` and `websockets`. All are pure Python or ship aarch64 wheels, but check on the Jetson that `pip install -r requirements.txt` gets wheels and does not compile.

## 7. Stress rule on the real rest recordings (T-05)

`python -m earable.eval_rest` replays every raw recording in `data/` the way `PhoneEarable` sees it (device timestamps, one `compute()` per second of receiver time, no heart rate after 3 s without PPG, a fresh pipeline after a gap of more than 5 s) and feeds the result to `hub.brain.Brain`, once with `BrainConfig()` and once with `BrainConfig.demo()`. All recordings are **at rest**, so every StressEvent is a false alarm. Results of 2026-12-05:

| Recording | Config | Seconds | HR (all / after 20 s) | Quality 0 / <0.3 / 0.3-0.6 / >=0.6 | HR median (IQR) | Baseline | Stress events | Rejected: no HR / quality / motion |
|---|---|---|---|---|---|---|---|---|
| eduroam_rest_2min | default | 101 | 90% / 98% | 8 / 2 / 0 / 91 | 65.7 (64.3 to 66.5) | 65.0 | 0 | 10 / 0 / 0 |
| eduroam_rest_2min | demo | 101 | 90% / 98% | 8 / 2 / 0 / 91 | 65.7 (64.3 to 66.5) | 62.4 | 0 | 10 / 0 / 0 |
| eduroam_dropout | default | 166 | 32% / 29% | 51 / 62 / 0 / 53 | 67.3 (65.8 to 70.3) | 66.3 | 0 | 113 / 0 / 0 |
| eduroam_dropout | demo | 166 | 32% / 29% | 51 / 62 / 0 / 53 | 67.3 (65.8 to 70.3) | 67.2 | **1** | 113 / 0 / 0 |
| earable_hr_60s | default | 48 | 40% / 25% | 26 / 3 / 0 / 19 | 72.5 (71.2 to 75.5) | none | 0 | 29 / 0 / 0 |
| earable_hr_60s | demo | 48 | 40% / 25% | 26 / 3 / 0 / 19 | 72.5 (71.2 to 75.5) | 75.5 | 0 | 29 / 0 / 0 |
| earable_stream_test (15 s) | both | 15 | 0% | 8 / 7 / 0 / 0 | none | none | 0 | 15 / 0 / 0 |

Motion level (median / max) over the whole recording: rest 2 min 0.009 / 0.012; dropout run 0.039 / 0.090 (earphone taken out and put back, laptop handled); 60 s run 0.023 / 0.032; 15 s run 0.096 / 0.114 (the first seconds, while the earphone was being settled).

What it means:

- **Coverage.** Clean rest (2 min): a heart rate in 98% of seconds after the 20 s warm-up. The quality has two peaks: about 1.0 for a good pulse and exactly 0.2 where the pipeline refuses (beats irregular or the two estimates disagree). Nothing lands between 0.3 and 0.6, so `min_quality=0.3` splits the two cleanly. The dropout run is low on purpose (earphone out, then 36 s without data).
- **The rule's input is rejected only because there is no heart rate** (last column). No second was rejected for quality below 0.3 or for motion above 0.5. At rest the motion level is 0.01 to 0.11, 4 to 50 times below `max_motion=0.5`, so that gate has not been tested on real movement.
- **False alarms.** Default config: 0 in all four recordings. Demo config: 1, in the dropout run: "HR 27% over baseline for 4 s", a pulse of 85 to 87 bpm for 6 s (baseline 67) right after the earphone had been out of the ear and the laptop's Wi-Fi had been cut and restored (quality 0.97, motion 0.03 to 0.04). The recording cannot tell a real pulse rise (the wearer was handling the laptop) from an artifact. The default config would not fire because it needs 10 s above the threshold.
- **The demo config's 8 s baseline is low.** In the 2 min recording it learned 62.4 bpm while the rest of the recording sat at 64 to 69 (default config, 60 s: 65.0). The highest ratio was 1.10 against a threshold of 1.20. It did not fire, but the margin is thin, so do the baseline step seated and still.
- **Outliers.** The dropout run has one single second of 46 bpm at quality 0.96, right after a refused stretch. It matches the low-band-edge peak from `docs/earable-device.md` section 6 (a slow wave of about 45 per minute). Too low to cause a stress alert, but it would distort a baseline learned from few samples. The pipeline follow-up (ignore the band edge) is still open.
- **No `BrainConfig` default was changed.** The data shows no problem with the defaults, and the one demo-config alarm cannot be shown to be an artifact.
- **Not covered.** There is no recording with real stress or movement, so the 1.2 ratio and the 10 s hold are not validated on the positive side. The 60 s and 15 s recordings are too short for a default-config baseline. Next recordings (T-21): a walk, stairs, and a minute after exercise.

Reproduce: `python -m earable.eval_rest` (about 2 s for all four files). Regression: `tests/test_earable_eval_rest.py` (a calm fixture and a 50 s slice of the 2 min recording must give no StressEvent).

## 8. IMU fall detection in the live path (T-15)

`FallWatcher` (`earable/fall.py`) takes the last 8 s of raw (not resampled) accelerometer samples from `EarableProcessor.acc_raw()` and runs `detect_impact_then_stillness` on them. `PhoneEarable` (given `publish_fall=bus.publish`, as `hub/app.py` does) and `ReplayEarable` call it once per second and publish `FallEvent(source="imu", confidence=...)`. Details:

- **Delay.** The pattern includes 0.5 s of bounce and 2 s of stillness after the impact, so the event comes 2.5 to 3.5 s after the impact. It is stamped with the hub time at recognition, not with the impact time, so the brain's countdown starts when the event arrives.
- **Confidence** is 0.6 for an impact at the 2.5 g threshold, rising to 0.9 at 5 g or more (the brain ignores below 0.5). It is a rough size measure, not a probability.
- **One event per fall.** An impact within 5 s of the previous one is ignored. A gap in the stream (over 0.2 s between samples) cuts the window, so a dropout cannot pass as "stillness". A new session (reconnect) starts a new watcher.
- **Independent of PPG.** It runs whenever accelerometer samples arrived in the last 3 s, also when PPG has stopped (that happened in T-02).
- **Rate.** The IMU streams at 50 Hz and a real impact can be shorter than 20 ms, so the sensor may under-read the peak. The demo config could ask for `100.0 stream` (the IMU supports 25, 50, 100 Hz) if a staged fall is missed. Untested.

Numbers on the recorded data (all at rest, `python -m earable.eval_rest`): 0 detections in 330 s of accelerometer data over the four recordings. The highest magnitude was 1.23 x the median (15 s run, while the earphone was being settled), 1.10 in the dropout run (earphone taken out and put back), 1.01 in the 2 min rest run. The threshold is 2.5, so there is a factor of about 2 of margin at rest.

Tests (`tests/test_earable_fall.py`): a synthetic fall (free-fall dip, 4 g impact, bounce, stillness) injected into calm synthetic data and into the real rest fixture is found exactly once, 2.5 to 4 s after the impact; the same impact followed by 2 Hz walking, a dropout, slow sway and calm data give no event; `PhoneEarable` against the fake relay publishes the event and does not on calm data.

Not tested: a real fall or a staged one with the earphone worn, walking, nodding, taking the earphone out and putting it down (an earphone dropped on a table and left still looks like a fall; the camera or the "I'm ok" button must settle that, the brain asks first for 20 s). Nobody has measured what a real fall does to the 50 Hz signal.
