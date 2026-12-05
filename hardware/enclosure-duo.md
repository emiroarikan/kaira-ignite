# Base station enclosure, two-part version (T-10)

The simplest of the three designs: no neck, no separate head. One shell holds everything and one back cover closes it. Two "ears" on the sides hold the Hama E80 speakers. Shell and ears are cut from one rounded outer shape, so the station reads as one body with two thin seams.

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
| `shell.stl` | Face with screen window and camera slot, sides, top, flat floor, Jetson rails, 2 screen ribs, 4 screw bosses, cable windows and screw holes for the ears | 239 x 190 on the bed, 136 tall | 356 cm³ |
| `cover.stl` | Back plate with vents (top and low behind the Jetson), a cable notch at the bottom left and 2 posts that press the screen forward | 233 x 158 flat | 92 cm³ |
| `ear_left.stl`, `ear_right.stl` | The outer thirds of the station: the speaker space (open only towards the shell), a hexagon grille in the outer wall, a partition behind the speaker, 4 M3 inserts | 136 x 187 grille side down, 72 tall | 642 cm³ each as a solid; most of it is infill when sliced, so the real plastic is far less. Check in the slicer |

The station stands 187 mm tall and is 384 mm wide with the ears (239 mm without).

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
3. **Camera:** plug a **90° USB-C cable** into the OAK-D Lite, with the cable pointing backward. From inside the box, slide the camera forward into the slot above the screen until it touches the lip; the face overlaps its front by 1.5 mm all round. The angled plug sits in a 60 x 14 mm pocket on the port's edge, and the cable runs back into the box. The slot is open at the back, and the box leans back, so put a bit of Blu-Tack or a foam strip on the slot's floor to stop the camera sliding back. The pocket spans the middle 60 mm, so it fits wherever the port sits along the edge.
4. **Cover:** put 4 M3 heat inserts in the bosses, then fit the cover with 4 M3 x 8 screws. Its posts hold the screen. The 19 V cable goes out through the notch at the bottom left.

5. **Ears:** put 4 M3 heat inserts into each ear's open side (2 in the wall in front of the speaker, 2 in the partition behind it). Each speaker is turned 90°: its front faces out to the side, behind the hexagon grille. Put the speaker into the ear, hold the ear against the shell's side and screw it on with 4 M3 x 8 from inside the shell. The speaker's back rests against the shell's side wall; its cables go straight through the window in that wall (50 mm wide) into the box and run back through the 22 mm gap beside the screen.

**Speaker audio:** the main speaker's 3.5 mm plug goes into the screen's headphone jack. The screen plays the audio it gets over HDMI, and the DP-to-HDMI cable should carry the Jetson's sound; pick the HDMI output once in the Jetson's sound settings. The jack is probably with the other inputs on the screen's left side, so an angled 3.5 mm plug or adapter keeps it inside the 22 mm gap. Its USB power plug goes into a Jetson USB port. The cable between the two speakers runs through the box from one side slot to the other.

## Printing

- **Shell:** face down on the bed, open back facing up. It needs no supports: the camera slot, ribs and rails all grow up from the face, and the bosses have cones under them. The floor and the side vents are at 80° because of the tilt, which prints fine.
- **Cover:** flat, posts up.
- **Ears:** grille side down on the bed, open side up. No supports. The rounded top and bottom edges start at the bed, so their lowest few mm may droop a little; a brim helps.
- The shell is 239 x 190 mm on the bed and 136 mm tall. That needs a bed of at least 245 x 195 mm (Bambu and Prusa MK4 fit; an Ender 3 at 220 x 220 does not). For a smaller bed, lower `LEFT_GAP` and `RIGHT_GAP` (each 1 mm saves 2 mm), if the adapters allow it. The time is not known yet; load the STLs in a slicer.

## Sizes: change them, then rebuild

All sizes are variables at the top of `enclosure_duo.py`. `DEPTH` is computed so the Jetson fits behind the screen.

| Variable | Now | What |
|---|---|---|
| `SCREEN_W, SCREEN_H, SCREEN_D` | 190, 115, 15 (measured) | Waveshare 7" in its case |
| `WINDOW_W, WINDOW_H`, `WINDOW_DX, WINDOW_DZ` | 159, 94, 0, 0 (from the measured borders: 15 mm sides, 10 mm top and bottom) | face opening, 0.5 mm inside the picture area |
| `JET_X, JET_Y, JET_H` | 90, 100, 35 (measured) | Jetson; `JET_Y` is the port edge |
| `OAK_W, OAK_H, OAK_D` | 90, 26, 17 (measured, depth includes the fins) | OAK-D Lite |
| `OAK_PORT` | "bottom" (**check**) | the edge with the USB-C port, lenses facing the room; "top" puts the pocket above the camera |
| `POCKET_W, POCKET_H` | 60, 14 | room for the angled plug's head |
| `SPK_W, SPK_H, SPK_D` | 70, 145, 67 (**Hama's listed size, measure**) | one Hama E80 speaker: width, height, depth incl. any knob; it is turned, so its depth sets the ear's width |
| `HEX`, `HEX_PITCH`, `HEX_MARGIN` | 6, 8, 8 | grille holes across the flats, their spacing, and how far inside the speaker's front edge the grille stops |
| `ANGLED_ADAPTERS` | True | 22 / 22 mm beside the screen; False gives 70 / 3 for straight plugs |
| `CABLE_GAP` | 6 | between the screen's back and the Jetson |
| `TILT` | 10° | lean back |
| `FIT` | 0.4 | gap around parts; raise it to 0.6 if the test print is tight |

Measure with a ruler. (`hardware/depth_scan.py` can measure parts with the OAK-D, but it is parked for now.)

## Not modelled yet

- How far the angled adapters stick out from the screen's side, once bought. If it is more than about 20 mm, raise the gaps.
- Which edge of the camera has the USB-C port (`OAK_PORT`), and the angled cable's head size once bought.
- The camera looks 10° up, because the face leans back. If fall detection needs to see more of the floor, the slot can be tilted down inside the face.
- Rubber feet: stick 4 on the floor.
