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
| eduroam_rest_2min | default | 101 | 92% / 100% | 8 / 0 / 0 / 93 | 65.7 (64.4 to 66.5) | 65.0 | 0 | 8 / 0 / 0 |
| eduroam_rest_2min | demo | 101 | 92% / 100% | 8 / 0 / 0 / 93 | 65.7 (64.4 to 66.5) | 62.4 | 0 | 8 / 0 / 0 |
| eduroam_dropout | default | 166 | 37% / 34% | 52 / 53 / 6 / 55 | 68.7 (66.0 to 73.7) | 66.3 | **1** | 105 / 0 / 0 |
| eduroam_dropout | demo | 166 | 37% / 34% | 52 / 53 / 6 / 55 | 68.7 (66.0 to 73.7) | 67.2 | **1** | 105 / 0 / 0 |
| earable_hr_60s | default | 48 | 46% / 36% | 26 / 0 / 0 / 22 | 72.1 (71.3 to 75.0) | none | 0 | 26 / 0 / 0 |
| earable_hr_60s | demo | 48 | 46% / 36% | 26 / 0 / 0 / 22 | 72.1 (71.3 to 75.0) | 75.5 | 0 | 26 / 0 / 0 |
| earable_stream_test (15 s) | both | 15 | 0% | 8 / 7 / 0 / 0 | none | none | 0 | 15 / 0 / 0 |

The table is the result **after** the band-edge change described below. Before it (lower edge 0.7 Hz) the coverage was 90% / 98%, 32% / 29%, 40% / 25% for the first three recordings, and the default config gave 0 stress events everywhere.

Motion level (median / max) over the whole recording: rest 2 min 0.009 / 0.012; dropout run 0.039 / 0.090 (earphone taken out and put back, laptop handled); 60 s run 0.023 / 0.032; 15 s run 0.096 / 0.114 (the first seconds, while the earphone was being settled).

What it means:

- **Coverage.** Clean rest (2 min): a heart rate in 100% of seconds after the 20 s warm-up (92% from the start). The quality has two peaks: about 1.0 for a good pulse and exactly 0.2 where the pipeline refuses (beats irregular or the two estimates disagree). In the clean run nothing lands between 0.3 and 0.6; the dropout run has 6 such seconds, around the earphone being put back. The dropout run is low on purpose (earphone out, then 36 s without data).
- **The rule's input is rejected only because there is no heart rate** (last column). No second was rejected for quality below 0.3 or for motion above 0.5. At rest the motion level is 0.01 to 0.11, 4 to 50 times below `max_motion=0.5`, so that gate has not been tested on real movement.
- **False alarms.** One, in the dropout run, with both configs: a pulse of 82 to 87 bpm for 10 to 14 s (baseline 67), right after the earphone had been out of the ear and the laptop's Wi-Fi had been cut and restored (quality 0.3 to 1.0, motion 0.03 to 0.04). It decays 87, 86, 85, 84, 82, then 74, like a real pulse settling after activity, so it may not be a false reading at all; the recording cannot tell. With the old band edge the default config did not fire, only because refused seconds cut the episode into pieces; the demo config (hold 4 s) fired then too. Two things make the rule fragile: values at quality 0.3 to 0.6 count as valid, and the hold timer survives gaps shorter than `stale_s` (10 s), so a patchy episode adds up. Not changed, because a rule change needs a recording with real stress to judge it.
- **The demo config's 8 s baseline is low.** In the 2 min recording it learned 62.4 bpm while the rest of the recording sat at 64 to 69 (default config, 60 s: 65.0). The highest ratio was 1.10 against a threshold of 1.20. It did not fire, but the margin is thin, so do the baseline step seated and still.
- **Outlier fixed (band edge).** The dropout run had one second of 46 bpm at quality 0.96 (and the spectrum picked about 46 on all three PPG colours for several seconds before it): a slow wave at 0.77 Hz that was stronger than the pulse (the finding of `docs/earable-device.md` section 6), and for one second the beat count agreed with it. `HR_BAND_HZ` in `earable/features.py` now starts at 0.9 Hz (54 bpm) instead of 0.7. On the three recordings the coverage went up (92%, 37%, 46% of seconds, was 90%, 32%, 40%) and the 46 is gone; the lowest reported value is now 65 bpm. Cost: a real pulse below 54 bpm is refused (no heart rate), not guessed. Test: `tests/test_earable_robust.py` (it fails with 0.7).
- **No `BrainConfig` default was changed.** The data shows no clear problem with the defaults, and the one alarm cannot be shown to be an artifact.
- **Not covered.** There is no recording with real stress or movement, so the 1.2 ratio and the 10 s hold are not validated on the positive side. The 60 s and 15 s recordings are too short for a default-config baseline. Next recordings (T-21): a walk, stairs, and a minute after exercise.

Reproduce: `python -m earable.eval_rest` (about 2 s for all four files). Regression: `tests/test_earable_eval_rest.py` (a calm fixture and a 50 s slice of the 2 min recording must give no StressEvent; the dropout recording is not in it because of the event above).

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
