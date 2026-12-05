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
| `shell.stl` | Face with screen window and camera slot, sides, top, flat floor, Jetson rails, 2 screen ribs, 4 screw bosses | 239 x 176 on the bed, 136 tall | 305 cm³ |
| `cover.stl` | Back plate with vents, a cable notch at the bottom left and 2 posts that press the screen forward | 233 x 145 flat | 86 cm³ |

That is about 390 cm³ (about 480 g PLA).

## Layout (measured sizes, 2026-12-05)

Screen 190 x 115 x 15, Jetson 90 x 100 x 35, OAK-D Lite 90 x 26 x 17 mm.

- **Screen centred, with the same frame on both sides.** Its HDMI and USB plugs stick out 65 mm from its left side, which would need a 70 mm left bezel. Instead, **90° adapters** turn both cables toward the back, so 22 mm is enough on each side (`ANGLED_ADAPTERS = True`). Setting it to `False` builds the straight-plug version: 70 mm on the left, 3 mm on the right and a column of holes on the left strip.
- **Buy:** one 90° HDMI adapter (male to female) and one angled USB cable (or adapter) for the screen's USB port. Angled adapters come in two directions (often sold as "90°" and "270°"). Hold the screen and check which one points the cable to the back, or buy both; they are cheap.
- **Jetson in the back right corner** with its port edge (the 100 mm side) facing left into the bay. The screen's cables come back through the 22 mm gap into the space left of the Jetson (134 mm wide), where the Jetson's ports are, so all cables stay inside.
- Only the 19 V cable (and a keyboard while developing) leaves through the notch at the bottom left of the cover.
- **Cable lengths:** buy short ones if you can, about 30 cm DP-to-HDMI and 30 cm USB. A spare 1.5 m cable can be coiled in the bay, but it is bulky. 

## How it goes together

1. **Screen:** plug its HDMI and USB cables in first, then slide it in from the back, face against the window, with its bottom edge on the two ribs.
2. **Jetson:** stand it on the floor in the back right corner, between the short rails, ports facing left. Nothing is screwed to it.
3. **Camera:** slide the OAK-D Lite into the slot above the screen from the front. A 1/4"-20 screw goes up through the slot's floor into its tripod hole, from inside through the open back. The cable leaves through the slot's back wall.
4. **Cover:** put 4 M3 heat inserts in the bosses, then fit the cover with 4 M3 x 8 screws. Its posts hold the screen. The 19 V cable goes out through the notch at the bottom left.

Speakers are not in the enclosure. The Hama E80 stand next to it.

## Printing

- **Shell:** face down on the bed, open back facing up. It needs no supports: the camera slot, ribs and rails all grow up from the face, and the bosses have cones under them. The floor and the side vents are at 80° because of the tilt, which prints fine.
- **Cover:** flat, posts up.
- The shell is 239 x 176 mm on the bed and 136 mm tall. That needs a bed of at least 245 x 180 mm (Bambu and Prusa MK4 fit; an Ender 3 at 220 x 220 does not). For a smaller bed, lower `LEFT_GAP` and `RIGHT_GAP` (each 1 mm saves 2 mm), if the adapters allow it. The time is not known yet; load the STLs in a slicer.

## Sizes: change them, then rebuild

All sizes are variables at the top of `enclosure_duo.py`. `DEPTH` is computed so the Jetson fits behind the screen.

| Variable | Now | What |
|---|---|---|
| `SCREEN_W, SCREEN_H, SCREEN_D` | 190, 115, 15 (measured) | Waveshare 7" in its case |
| `WINDOW_W, WINDOW_H`, `WINDOW_DX, WINDOW_DZ` | 159, 94, 0, 0 (from the measured borders: 15 mm sides, 10 mm top and bottom) | face opening, 0.5 mm inside the picture area |
| `JET_X, JET_Y, JET_H` | 90, 100, 35 (measured) | Jetson; `JET_Y` is the port edge |
| `OAK_W, OAK_H, OAK_D` | 90, 26, 17 (measured) | OAK-D Lite |
| `ANGLED_ADAPTERS` | True | 22 / 22 mm beside the screen; False gives 70 / 3 for straight plugs |
| `CABLE_GAP` | 6 | between the screen's back and the Jetson |
| `TILT` | 10° | lean back |
| `FIT` | 0.4 | gap around parts; raise it to 0.6 if the test print is tight |

Measure with a ruler. (`hardware/depth_scan.py` can measure parts with the OAK-D, but it is parked for now.)

## Not modelled yet

- How far the angled adapters stick out from the screen's side, once bought. If it is more than about 20 mm, raise the gaps.
- The OAK-D Lite's USB-C plug direction (the slot's back wall has a 60 x 14 mm opening).
- Rubber feet: stick 4 on the floor.
