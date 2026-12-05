# Base station enclosure, MVP (T-10)

A console-style box: the 7" screen leans back at 55°, two speaker grilles sit in the front face, the OAK-D Lite stands on top, the Jetson sits inside on feet. **All sizes are vendor numbers or guesses.** Fill in `enclosure-dimensions.md`, change the variables at the top of `enclosure_mvp.py`, rebuild.

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_mvp.py
```

Writes `hardware/enclosure/`: `enclosure_mvp.blend`, `stl/` (3 parts), `previews/` (front, back, side cutaway). The script prints watertight checks and the overlap of each dummy part with the body (should be about 0).

## Parts to print (lean version: 2 mm walls, body in two halves)

| File | What | Plastic | Rough time, normal / fast printer |
|---|---|---|---|
| `base_body_left.stl` | Left half of the shell: speaker tube, Jetson tray, camera cradle half, vents, 4 seam bosses with M3 heat-insert holes | 136 cm³ | ~7 h / ~3 h |
| `base_body_right.stl` | Right half, same but with M3 clearance holes in the bosses | 136 cm³ | ~7 h / ~3 h |
| `screen_bezel.stl` | Frame that holds the screen on the slope, 4 screw holes | 126 cm³ | ~7 h / ~3 h |
| `back_plate.stl` | Closes the back: port window, exhaust slots, 4 holes | 53 cm³ | ~3 h / ~1 h |

Total about 450 cm³ (about 560 g PLA), down from 725 cm³ in the first version: roughly 25 h on a normal printer, 10 h on a fast one. **The four parts are independent, so on 3-4 printers at once the wall-clock time is the longest single part (about 7 h normal, 3 h fast).** The times are rough, from volume only. Load the STLs in the slicer for real numbers.

Each half is 104 x 140 x 196 mm. Print it with the open back (or the seam face) on the bed. Print the bezel flat on its back (the face that touches the slope). Start with the back plate or the bezel as a first test.

Assembly: push M3 brass heat inserts (the hardware desk has them) into the four holes of the left half with a soldering iron, then join the halves with M3 x 16-20 screws from inside, a drop of glue along the seam, close the back with the plate (4 screws), screw the bezel to the slope.

## Airflow

Cool air in: side slots (low, both sides) and floor slots under the Jetson. Hot air out: top slots above the Jetson and beside the camera, plus slots in the back plate. The Jetson stands on 6 mm posts so air passes under it. This is a passive stack with the Jetson's own fan; check `tegrastats` temperatures under load (T-17).

## What is a guess (verify, then change the variable)

| Variable | Now | Check |
|---|---|---|
| `SCREEN_W/H/D` | 192 x 116 x 17.5 | The Waveshare in its case, with cables plugged in |
| `JET_H`, `JET_Y0` | 30, 50 | Height with heatsink and fan; which side the ports are on (the model assumes the back) |
| `SPK_D`, `SPK_DEPTH` | 45, 25 | The speaker drivers you really use. The Hama E80 (70 x 145 x 67) does not fit, so it stays on the desk |
| `OAK_*` | 91 x 28 x 17.5 | Where the USB-C plug is (the cradle has a notch and a slot at the back) |
| `TILT` | 55° | Taste |

## Not done yet

- The 2 mm walls are a trade-off: use `WALL = 3.0` if it feels flimsy.
- No microSD access hatch and no mounting holes for the Jetson board (the tray only guides it; add holes once measured).
- The screen bezel and back plate screw into 3 mm walls and bosses (self-tapping M3); heat-set inserts would be better.
- DP-to-HDMI adapter and 19 V plug clearance behind the back plate are not modelled.
- Cable routing for the OAK-D Lite is a guess (notch plus top slot).
