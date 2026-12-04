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
| Fall (T-15) | Impact over 2.5 g, then 2 s of stillness (`earable/fall.py`) | New |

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
