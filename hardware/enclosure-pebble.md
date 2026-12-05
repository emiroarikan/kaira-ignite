# Base station enclosure, "pebble" version (T-10)

A friendlier alternative to the two-part box in [enclosure-duo.md](enclosure-duo.md). It has the same insides and the same two printed parts (shell and back cover), with a softer, more character-like outside:

- **Pebble outline:** a 48 mm corner radius seen from the front (the box uses 26) and a 12 mm rounded rim around the face.
- **Two round ears on top,** printed with the shell. They are flush with the face, so when the shell prints face down they stand up from the bed and still need no supports. Paint them, or print the shell plain.
- **More room above the camera and below the screen,** so the camera's opening and the smile of air holes sit on the flat part of the face.

![front](enclosure/pebble/previews/front_3q.jpg)
![open](enclosure/pebble/previews/back_open.jpg)

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_pebble.py
```

It writes `hardware/enclosure/pebble/` (`enclosure_pebble.blend`, `stl/shell.stl`, `stl/cover.stl`, `previews/`) and prints the same report as the duo.

## Differences from the duo

| | Duo (box) | Pebble |
|---|---|---|
| Corner radius / face rim | 26 / 7 mm | 48 / 12 mm |
| Ears | none | 2 discs, 38 mm across, 22 mm thick |
| Height | 187 mm | about 228 mm with the ears |
| Shell on the bed | 239 x 190 mm | 239 x 232 mm |
| Jetson | 10 mm from the right wall | 46 mm from the right wall, clear of the rounder bottom corner; the cable space left of it is 98 mm wide |

Assembly, cables, the camera pocket, the speakers (outside) and every size variable are the same as the duo; see [enclosure-duo.md](enclosure-duo.md). The pebble-only variables are at the top of `enclosure_pebble.py`: `R_FRONT`, `EDGE`, `TOP_MARGIN`, `EAR_R`, `EAR_X`, `EAR_UP`, `EAR_DEPTH` and `JET_SIDE_CLEAR`.

The shell is 239 x 232 mm on the bed, too big for the Prusa Core One (250 x 220) either way round, so **print it on the Core One L** (300 x 300). The cover fits either printer. For the Core One instead, the shell must come below 220 mm: lower `EAR_UP` to 0.4 and use smaller ears (`EAR_R` about 12), or drop the ears. If `EAR_UP` goes below 0.4, the ears overlap the flat face and the shell stops being watertight.
