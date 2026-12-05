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
| `shell.stl` | Face with screen window and camera slot, sides, top, flat floor, Jetson rails, 2 screen ribs, 4 screw bosses | 239 x 190 on the bed, 136 tall | 328 cm³ |
| `cover.stl` | Back plate with vents, a cable notch at the bottom left and 2 posts that press the screen forward | 233 x 158 flat | 94 cm³ |

That is about 420 cm³ (about 520 g PLA). The station stands 187 mm tall.

## Layout (measured sizes, 2026-12-05)

Screen 190 x 115 x 15, Jetson 90 x 100 x 35, OAK-D Lite 90 x 26 x 17 mm.

- **Screen centred, with the same frame on both sides.** Its HDMI and USB plugs stick out 65 mm from its left side, which would need a 70 mm left bezel. Instead, **90° adapters** turn both cables toward the back, so 22 mm is enough on each side (`ANGLED_ADAPTERS = True`). Setting it to `False` builds the straight-plug version: 70 mm on the left, 3 mm on the right and a column of holes on the left strip.
- **Buy:** one 90° HDMI adapter (male to female) and one angled USB cable (or adapter) for the screen's USB port. Angled adapters come in two directions (often sold as "90°" and "270°"). Hold the screen and check which one points the cable to the back, or buy both; they are cheap.
- **Jetson in the back right corner** with its port edge (the 100 mm side) facing left into the bay. The screen's cables come back through the 22 mm gap into the space left of the Jetson (134 mm wide), where the Jetson's ports are, so all cables stay inside.
- Only the 19 V cable, the speaker's two cables and a keyboard while developing leave through the notch at the bottom left of the cover. The notch is open at the bottom, so the cables drop in; the plugs don't have to pass through it.
- **Cable lengths:** buy short ones if you can, about 30 cm DP-to-HDMI and 30 cm USB. A spare 1.5 m cable can be coiled in the bay, but it is bulky. 

## How it goes together

1. **Screen:** plug its HDMI and USB cables in first, then slide it in from the back, face against the window, with its bottom edge on the two ribs.
2. **Jetson:** stand it on the floor in the back right corner, between the short rails, ports facing left. Nothing is screwed to it.
3. **Camera:** plug a **90° USB-C cable** into the OAK-D Lite, with the cable pointing backward. From inside the box, slide the camera forward into the slot above the screen until it touches the lip; the face overlaps its front by 1.5 mm all round. The angled plug sits in a 60 x 14 mm pocket on the port's edge, and the cable runs back into the box. The slot is open at the back, and the box leans back, so put a bit of Blu-Tack or a foam strip on the slot's floor to stop the camera sliding back. The pocket spans the middle 60 mm, so it fits wherever the port sits along the edge.
4. **Cover:** fit it into the back opening and drive 4 **M3 x 12** screws through it into the shell's bosses. The bosses have 2.6 mm holes, so the screws cut their own thread in the plastic: no heat inserts, no soldering iron. Turn each one in slowly until it is snug, and don't over-tighten (PLA threads strip). Its posts hold the screen. The 19 V cable goes out through the notch at the bottom left.

Speakers are not in the enclosure: the Hama E80 stand next to it. Their 3.5 mm plug goes into the screen's headphone jack (the screen plays the HDMI audio; an angled plug keeps it inside the 22 mm gap) and their USB power plug into a Jetson USB port. Both cables come in through the cover's notch.

## Printing

`python hardware/slice_core_one.py` (add `--nozzle std` for a plain 0.4 nozzle) slices both parts for the KIT Prusa Core One with Prusa's own settings and Generic PLA. It puts each part in its print orientation and writes `hardware/print/<part>_<nozzle>.bgcode` (copy it to the printer's USB stick) and a `.3mf` project to open on a laptop. It needs PrusaSlicer (`brew install --cask prusaslicer`).

| Part | Orientation | 0.4 high-flow nozzle | Plain 0.4 nozzle |
|---|---|---|---|
| Shell | face down: the screen and camera openings lie on the sheet; supports on the build plate only (the rounded face rim) | 0.25 mm SPEED: **4 h 57 min**, 230 g | 0.20 mm SPEED: **6 h 27 min**, 227 g |
| Cover | outer face down, the two posts standing up | 0.25 mm SPEED: **1 h 56 min**, 45 g | 0.20 mm SPEED: 2 h 25 min, 43 g |

![the shell cut at 6 heights as it prints](enclosure/duo/previews/print_layers.png)

The shell cut at six heights in print orientation: it is a hollow box with thin walls, not a solid block. Walls are 1.6 mm (4 lines of a 0.4 nozzle); at 2.4 mm the shell took 6 h 51 min. Both side walls and the cover have hexagon vents (14 mm across, 3 mm bars; `HEX`, `HEX_PITCH`). Their corners point up as the shell prints, so they need no support. Small hexagons (6 mm) made the print slower (5 h 34 min), because the nozzle traces every hole; these big ones cost the shell 13 min and save the cover 6 min. These are PrusaSlicer's estimates (normal mode), all under the organisers' 10 h limit. The shell is 237 x 188 mm on the Core One's 250 x 220 bed, so it fits with about 5 mm to spare on each side; there is no brim. Print the shell first, then the cover.

## Sizes: change them, then rebuild

All sizes are variables at the top of `enclosure_duo.py`. `DEPTH` is computed so the Jetson fits behind the screen.

| Variable | Now | What |
|---|---|---|
| `SCREEN_W, SCREEN_H, SCREEN_D` | 190, 115, 15 (measured) | Waveshare 7" in its case |
| `WINDOW_W, WINDOW_H`, `WINDOW_DX, WINDOW_DZ` | 159, 94, 0, 0 (from the measured borders: 15 mm sides, 10 mm top and bottom) | face opening, 0.5 mm inside the picture area |
| `JET_X, JET_Y, JET_H` | 90, 100, 35 (measured) | Jetson; `JET_Y` is the port edge |
| `OAK_W, OAK_H, OAK_D` | 90, 26, 17 (measured, depth includes the fins) | OAK-D Lite |
| `OAK_PORT` | "bottom" (checked) | the edge with the USB-C port, lenses facing the room; "top" puts the pocket above the camera |
| `POCKET_W, POCKET_H` | 60, 14 | room for the angled plug's head |
| `ANGLED_ADAPTERS` | True | 22 / 22 mm beside the screen; False gives 70 / 3 for straight plugs |
| `CABLE_GAP` | 6 | between the screen's back and the Jetson |
| `TILT` | 10° | lean back |
| `FIT` | 0.4 | gap around parts; raise it to 0.6 if the test print is tight |

Measure with a ruler. (`hardware/depth_scan.py` can measure parts with the OAK-D, but it is parked for now.)

## Not modelled yet

- How far the angled adapters stick out from the screen's side, once bought. If it is more than about 20 mm, raise the gaps.
- The angled USB-C cable's head size, once bought (the pocket is 60 x 14 mm).
- The camera looks 10° up, because the face leans back. If fall detection needs to see more of the floor, the slot can be tilted down inside the face.
- Rubber feet: stick 4 on the floor.
