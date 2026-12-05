# Base station enclosure, two-part version (T-10)

The simplest of the three designs: no neck, no separate head. One shell holds everything and one back cover closes it.

![front](enclosure/duo/previews/front_3q.jpg)
![open](enclosure/duo/previews/back_open.jpg)

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_duo.py              # with renders
/Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_duo.py -- --no-render
```

It writes `hardware/enclosure/duo/`: `enclosure_duo.blend`, `stl/shell.stl`, `stl/cover.stl` and `previews/`. The report it prints says whether each part is watertight, whether anything overlaps (parts with the screen, Jetson and camera dummies, and the two parts with each other), and the shell's size on the bed. Last run: both parts watertight, no overlaps.

## Parts

| File | What | Size | Plastic |
|---|---|---|---|
| `shell.stl` | Face with screen window and camera slot, sides, top, flat floor, Jetson rails, 2 screen ribs, 4 screw bosses | 243 x 176 on the bed, 136 tall | 309 cm³ |
| `cover.stl` | Back plate with vents, a cable notch at the bottom left and 2 posts that press the screen forward | 237 x 145 flat | 87 cm³ |

That is about 396 cm³ (about 490 g PLA).

## Layout (measured sizes, 2026-12-05)

Screen 190 x 115 x 15, Jetson 90 x 100 x 35, OAK-D Lite 90 x 26 x 17 mm.

- **Cable bay on the left.** The screen's inputs are on its left side, so the screen sits 45 mm right of the left wall (`LEFT_GAP`) for the plugs and the bend of their cables. The column of holes on the left of the face sits in front of this bay.
- **Jetson in the back right corner** with its port edge (the 100 mm side) facing left into the bay. Its ports and the screen's inputs share the bay, so the DP-to-HDMI and USB cables stay inside and short. There is 138 mm of room left of the Jetson for the plugs and spare cable.
- Only the 19 V cable (and a keyboard while developing) leaves through the notch at the bottom left of the cover.
- **Cable lengths:** buy short ones if you can, about 30 cm DP-to-HDMI and 30 cm USB. A spare 1.5 m cable can be coiled in the bay, but it is bulky. With a 90° HDMI adapter at the screen, `LEFT_GAP` can drop to about 25 and the station gets 20 mm narrower.

## How it goes together

1. **Screen:** plug its HDMI and USB cables in first, then slide it in from the back, face against the window, with its bottom edge on the two ribs.
2. **Jetson:** stand it on the floor in the back right corner, between the short rails, ports facing left. Nothing is screwed to it.
3. **Camera:** slide the OAK-D Lite into the slot above the screen from the front. A 1/4"-20 screw goes up through the slot's floor into its tripod hole, from inside through the open back. The cable leaves through the slot's back wall.
4. **Cover:** put 4 M3 heat inserts in the bosses, then fit the cover with 4 M3 x 8 screws. Its posts hold the screen. The 19 V cable goes out through the notch at the bottom left.

Speakers are not in the enclosure. The Hama E80 stand next to it.

## Printing

- **Shell:** face down on the bed, open back facing up. It needs no supports: the camera slot, ribs and rails all grow up from the face, and the bosses have cones under them. The floor and the side vents are at 80° because of the tilt, which prints fine.
- **Cover:** flat, posts up.
- The shell is 243 x 176 mm on the bed and 136 mm tall. That needs a bed of at least 250 x 180 mm (Bambu, Prusa MK4 and Prusa Core One fit; an Ender 3 at 220 x 220 does not). If the bed is smaller, use a 90° HDMI adapter and set `LEFT_GAP = 25` (223 mm). The time is not known yet; load the STLs in a slicer.

## Sizes: change them, then rebuild

All sizes are variables at the top of `enclosure_duo.py`. `DEPTH` is computed so the Jetson fits behind the screen. Change these when the measurements come in:

| Variable | Now (vendor or guess) | What |
|---|---|---|
| `SCREEN_W, SCREEN_H, SCREEN_D` | 190, 115, 15 (measured) | Waveshare 7" in its case |
| `WINDOW_W, WINDOW_H`, `WINDOW_DX, WINDOW_DZ` | 160, 92, 0, 0 (**not measured**) | visible area, and its offset if it is off-centre |
| `JET_X, JET_Y, JET_H` | 90, 100, 35 (measured) | Jetson; `JET_Y` is the port edge |
| `OAK_W, OAK_H, OAK_D` | 90, 26, 17 (measured) | OAK-D Lite |
| `LEFT_GAP`, `RIGHT_GAP` | 45, 3 | room left of the screen for its plugs, and right of it |
| `CABLE_GAP` | 6 | between the screen's back and the Jetson |
| `TILT` | 10° | lean back |
| `FIT` | 0.4 | gap around parts; raise it to 0.6 if the test print is tight |

To measure a part with the camera, run `python hardware/depth_scan.py --name jetson`. It prints W x D x H and saves `dims.json` plus a rough `model.stl` that you can import next to the enclosure in Blender. This is accurate to a few mm, so check the fit-critical sizes (screen case, window) with a ruler.

## Not modelled yet

- The window position: measure the black border around the visible area (left, right, top, bottom) and set `WINDOW_*`.
- How far the screen's plugs stick out: measure them plugged in, including the cable's bend, and set `LEFT_GAP`.
- The OAK-D Lite's USB-C plug direction (the slot's back wall has a 60 x 14 mm opening).
- Rubber feet: stick 4 on the floor.
