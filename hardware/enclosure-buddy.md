# Base station enclosure, "desk buddy" variant (T-10, D-014)

A friendlier alternative to the console box in `enclosure-mvp.md`. The station looks like a small companion instead of a medical device:

- **Head:** a rounded frame that holds the 7" screen almost upright (12° lean back). The screen shows the companion's face, so the whole station reads as a character.
- **Ears:** two round speaker pods on the sides of the head (45 mm drivers), peach in the renders. Print them in a second colour or paint them.
- **Brow:** the OAK-D Lite sits on top of the head in a pocket that is open to the front, so the lenses see out.
- **Neck:** a short oval neck that carries the screen, camera and speaker cables down into the body.
- **Body:** a rounded box that hides the Jetson, with side intake slots, a smiling row of air holes on the front, exhaust slots on top behind the neck, and a port window at the back.

![front](enclosure/buddy/previews/front_3q.jpg)

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_buddy.py
```

Writes `hardware/enclosure/buddy/`: `enclosure_buddy.blend`, `stl/` (4 parts), `previews/` (front, front_3q, side, back_3q). The script prints a report: each part is watertight, and nothing overlaps (parts with the Jetson, screen, camera and speaker dummies, and parts with each other). Last run: all watertight, no overlaps, 275 mm tall overall.

## Parts

| File | What | Plastic |
|---|---|---|
| `head_shell.stl` | Face frame with the screen window, ears, camera pocket; open at the back | 173 cm³ |
| `head_back.stl` | Back cover of the head; 4 posts press the screen against the face; vent slots | 67 cm³ |
| `body_shell.stl` | Body with the neck; open at the bottom; 4 side bosses for M3 heat inserts | 187 cm³ |
| `base_plate.stl` | Floor: Jetson posts, floor vents, 4 feet, screws into the side bosses | 71 cm³ |

Total about 500 cm³ (about 620 g PLA), close to the lean MVP (450 cm³). No time estimate yet: load the STLs in a slicer.

## Known problems (fix before printing)

- **The head with its ears is 272 mm wide.** That does not fit a 250-256 mm bed. Either print the ears as separate parts and glue them on, or shrink `EAR_DEPTH`/`HEAD_MARGIN`. Ask KIT Nova about bed sizes first (T-10).
- **The body's ceiling is a large flat overhang** when printed upright. It needs tree supports inside, or a split along the middle like the MVP.
- **The head is attached to the neck only by contact.** It still needs two screws or a clip between the neck top and the head's bottom wall.
- **Not modelled yet:** the screen's own cable plugs (the head has 14 mm behind the screen for them), the DP-to-HDMI adapter, 19 V plug clearance, and a microSD hatch.
- **Every bought-part size is a vendor number or a guess.** Measure the parts (`enclosure-dimensions.md`), change the variables at the top of the script, and rebuild.

## Why a second design

D-014 asks for the station to look like a friendly desk buddy, not a box with a screen. Both scripts stay in the repo. The MVP is the safe print; this one is the version for the pitch, once someone has checked it fits.
