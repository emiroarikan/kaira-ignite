# Bosphorus: Personal Companion (working title)

KA:IGNITE hardware hackathon, KIT nova, Karlsruhe, 4-6 December 2026.
Track: **Personal Companion**.

> Status: first draft. The idea, scope and hardware may still change. Anything marked **TBD** is not decided yet.

## Team

- Emirhan Arıkan
- Bahadır Polat

## Idea

An assistive companion for elderly and visually impaired people. The person wears an earphone with sensors (OpenEarable). A base station in the room reads the signals, decides what is going on, and talks to the person with a natural voice.

Three possible behaviours. We may build only one or two of them:

1. **Calming:** detect stress from the earphone sensors (heart rate, skin temperature, motion) and respond with a calming voice message.
2. **Guidance:** estimate where the person is relative to the base station (BLE signal strength, optionally head direction from the IMU) and give spoken directions back to the station.
3. **Safety and awareness:** detect falls with a camera and describe what the camera sees when the person asks.

## Planned architecture

```
 OpenEarable (worn)
   PPG, IMU, skin temp, mics
        |  BLE
        v
 Base station (Jetson Orin Nano in hand; Raspberry Pi 5 optional; hub choice TBD)
   - reads earphone signals
   - camera: fall detection / scene description
   - decision logic (stress, location, fall)
        |  HTTPS
        v
 Cloud services
   - ElevenLabs: text to speech (and speech to text if needed)
   - LLM for wording and scene description
   - n8n for workflow glue (TBD)
        |
        v
 Audio out: speaker at the station (or phone / earphone via LE Audio, TBD)
```

Open technical questions:

- How do we get live data from the OpenEarable to the hub? Direct BLE to the Pi, or through a phone app (TBD).
- Can we play audio into the earphone? It needs an Android phone with LE Audio. Fallback: a speaker at the station.
- BLE signal strength is noisy. We aim for zone-level location (near / far / which room), not exact distance.

## Hardware

Picked up from the hackathon hardware desk on 2026-12-04. Everything must be returned complete at the end of the event.

| Role | Item | Qty | Status |
|---|---|---|---|
| Wearable | OpenEarable 2.0.1 kit (demonstration/prototype, non-medical use only) | 1 | In hand |
| Hub / compute | NVIDIA Jetson Orin Nano Developer Kit (model P3766, input 9-19 V, 5 A max) | 1 | In hand |
| Display | Waveshare 7" HDMI LCD (H) with case, SKU 13857 | 1 | In hand |
| Camera | Luxonis DepthAI OAK-D Lite (A00483) | 1 | In hand |
| Camera | WowRobo-Camera-101, 2 MP USB camera module (SO-101 type) | 1 | In hand |
| Audio out | Hama Stereo Speaker E80 | 1 | In hand |
| Audio in | DFRobot SEN0487 silicon MEMS microphone | 1 | In hand |
| Motion sensor | Boardoza BNO055 IMU module | 1 | In hand |
| Storage | SanDisk Ultra 64 GB microSDXC (UHS-I, A1) | 1 | In hand |
| Power | Sandberg Travel Powerbank 20000 PD65W | 1 | In hand |
| Cable | StarTech USB-C to USB-C, USB 2.0, 3 m (USB2CC3M) | 1 | In hand |
| Prototyping | by.B breadboard and jumper wire set, 224 pcs (BYB-3-74S5230) | 1 | In hand |
| Wiring | Renkforce jumper cable 40-pin, 0.3 m, male-female | 1 | In hand |
| Wiring | Renkforce jumper cable 40-pin, 0.3 m, female-female | 1 | In hand |

Not in hand yet (reserved in the form, not confirmed at pickup): Raspberry Pi 5 8 GB kit, Arduino UNO Q kit, Arduino Nano ESP32.

Optional, available any time from the desk (large stock): Raspberry Pi Pico 2 W / Pico 2 WH. Possible use: extra BLE nodes or small sensor nodes. Not required for the core demo.

## Repository layout (proposed)

```
.
├── README.md
├── docs/           notes, diagrams, pitch material
├── hub/            code running on the Raspberry Pi
├── vision/         camera / fall detection code
├── earable/        OpenEarable data collection and parsing
└── voice/          ElevenLabs and prompt logic
```

## Getting started

TBD. Will list setup steps, required API keys (ElevenLabs etc.) and how to run the demo. Keep keys in a local `.env` file and never commit it.

## Plan for the weekend

- [ ] Pick up hardware, confirm what we actually got
- [ ] Get sensor data from the OpenEarable
- [ ] Get ElevenLabs speaking from the hub
- [ ] First end-to-end loop: signal in, decision, voice out
- [ ] Camera and fall detection (if time allows)
- [ ] Zone-level location with BLE (if time allows)
- [ ] Demo script and pitch

## Decisions log

| Date | Decision |
|---|---|
| 2026-12-04 | Track: Personal Companion. Target users: elderly and visually impaired. |
