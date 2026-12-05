# Base station enclosure, MVP (T-10)

A console-style box: the 7" screen leans back at 55°, two speaker grilles sit in the front face, the OAK-D Lite stands on top, the Jetson sits inside on feet. **All sizes are vendor numbers or guesses.** Fill in `enclosure-dimensions.md`, change the variables at the top of `enclosure_mvp.py`, rebuild.

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_mvp.py
```

Writes `hardware/enclosure/`: `enclosure_mvp.blend`, `stl/` (3 parts), `previews/` (front, back, side cutaway). The script prints watertight checks and the overlap of each dummy part with the body (should be about 0).

## Parts to print

| File | What | Size (mm) |
|---|---|---|
| `base_body.stl` | Shell, open at the back: speaker tubes and grilles, Jetson tray on 6 mm feet, camera cradle, vents, 4 screw bosses | 224 W x 160 D x 203 H (with the cradle) |
| `back_plate.stl` | Closes the back: port window for the cables, exhaust slots, 4 holes | 224 x 173 x 3 |
| `screen_bezel.stl` | Frame that holds the screen on the slope: pocket for the cased screen, 160 x 92 window, 4 holes | 216 x 140 x 20.5, printed flat |

Print `base_body` with the open back on the bed (no supports for most of it). It needs a bed of about 225 x 205 mm, so a 220 mm bed is too small: reduce `BODY_W` or `BEZEL_MARGIN`, or split it.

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

- No microSD access hatch and no mounting holes for the Jetson board (the tray only guides it; add holes once measured).
- The screen bezel and back plate screw into 3 mm walls and bosses (self-tapping M3); heat-set inserts would be better.
- DP-to-HDMI adapter and 19 V plug clearance behind the back plate are not modelled.
- Cable routing for the OAK-D Lite is a guess (notch plus top slot).
