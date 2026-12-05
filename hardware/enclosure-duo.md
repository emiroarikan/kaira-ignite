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
| `shell.stl` | Face with screen window and camera slot, sides, top, flat floor, 2 Jetson rails, 2 screen ribs, 4 screw bosses | 203 x 179 on the bed, 121 tall | 250 cm³ |
| `cover.stl` | Back plate with vents, a port notch at the bottom and 2 posts that press the screen forward | 197 x 151 flat | 66 cm³ |

That is about 316 cm³ (about 390 g PLA), down from 500 cm³ (buddy) and 450 cm³ (MVP).

## How it goes together

1. **Screen:** slide it in from the back, face down against the window, with its bottom edge on the two ribs.
2. **Jetson:** stand it on the floor between the two rails, ports to the back. Nothing is screwed to it.
3. **Camera:** slide the OAK-D Lite into the slot above the screen from the front. A 1/4"-20 screw goes up through the slot's floor into its tripod hole, from inside through the open back. The cable leaves through the slot's back wall.
4. **Cover:** put 4 M3 heat inserts in the bosses, then fit the cover with 4 M3 x 8 screws. Its posts hold the screen. The cables (19 V, USB) go out through the notch at the bottom.

Speakers are not in the enclosure. The Hama E80 stand next to it.

## Printing

- **Shell:** face down on the bed, open back facing up. It needs no supports: the camera slot, ribs and rails all grow up from the face, and the bosses have cones under them. The floor and the side vents are at 80° because of the tilt, which prints fine.
- **Cover:** flat, posts up.
- The shell is 203 x 179 mm, so it fits a 220 x 220 bed or larger. The height is 121 mm. The time is not known yet; load the STLs in a slicer.

## Sizes: change them, then rebuild

All sizes are variables at the top of `enclosure_duo.py`. `DEPTH` is computed so the Jetson fits behind the screen. Change these when the measurements come in:

| Variable | Now (vendor or guess) | What |
|---|---|---|
| `SCREEN_W, SCREEN_H, SCREEN_D` | 192, 116, 17.5 | Waveshare 7" in its case |
| `WINDOW_W, WINDOW_H`, `WINDOW_DX, WINDOW_DZ` | 160, 92, 0, 0 | visible area, and its offset if it is off-centre |
| `JET_W, JET_D, JET_H` | 100, 79, 30 | Jetson with fan and feet |
| `OAK_W, OAK_H, OAK_D` | 91, 28, 17.5 | OAK-D Lite |
| `CABLE_GAP` | 10 | room behind the screen for its plugs |
| `TILT` | 10° | lean back |
| `FIT` | 0.4 | gap around parts; raise it to 0.6 if the test print is tight |

To measure a part with the camera, run `python hardware/depth_scan.py --name jetson`. It prints W x D x H and saves `dims.json` plus a rough `model.stl` that you can import next to the enclosure in Blender. This is accurate to a few mm, so check the fit-critical sizes (screen case, window) with a ruler.

## Not modelled yet

- Where the screen's plugs are (HDMI, USB touch, power). There are 10 mm behind it and 3 mm at the sides; if the plugs are on a side, raise `SIDE_GAP`.
- The DP-to-HDMI adapter's length behind the Jetson, and the OAK-D Lite's USB-C plug direction.
- Rubber feet: stick 4 on the floor.
