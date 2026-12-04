# Base station enclosure — dimensions & layout checklist (T-10)

Fill in the blanks below with actual caliper/ruler measurements before modelling the enclosure in `hardware/` (Blender / STL).

> **Borrowed hardware rule ([AGENTS.md](../AGENTS.md)):** Do not permanently modify or damage the Jetson, Waveshare case, or cameras. Prefer a non-destructive cradle, drop-in bay, or standard screw mounts so everything returns complete.

---

## 1. Layout & print decisions

Tick or write your choice:

- **Waveshare 7" LCD (SKU 13857) mounting:**
  - [ ] Keep inside its existing Waveshare protective case (recommended for non-destructive return)
  - [ ] Mount bare LCD board only
- **Included on/in the hub enclosure:**
  - [x] Jetson Orin Nano Dev Kit (`P3766`)
  - [x] Waveshare 7" touchscreen
  - [ ] OAK-D Lite camera mount on top bezel (clip or 1/4"-20 tripod screw) — or separate on desk?
  - [ ] Hama E80 speakers — separate on desk, or side-docked?
  - [ ] Sandberg 20000 PD65W powerbank — inside base, or wall-powered only (19 V DC barrel)?
- **Screen tilt angle:** `___ °` (typical desktop console: `50°`–`60°`)
- **Assembly / fasteners:**
  - [ ] Screwless slide / snap-fit
  - [ ] Screws / heat-set inserts (size available: `___`, e.g. M3)
- **3D printer limits:**
  - Max bed volume (`X × Y × Z`): `___ × ___ × ___ mm`
  - Filament / nozzle: `___` (e.g. PLA, 0.4 mm nozzle)

---

## 2. Physical measurements to take

*(Reference values below come from vendor specs and must be verified on our physical units with plugs attached.)*

### A. Waveshare 7" HDMI LCD (H) with case (SKU 13857)

*(Vendor specs list ~`164.9 × 124.3 mm` for the bare board and ~`191 × 115 × 17 mm` for the cased unit — measure the actual unit in hand.)*

- **Outer `W × H × D` (as mounted):** `___ × ___ × ___ mm`
- **Bezel margins to active glass / touch area** (only needed if a front bezel overlaps the screen):
  - Top: `___ mm` | Bottom: `___ mm` | Left: `___ mm` | Right: `___ mm`
- **Cable & plug stick-out** (plug cables in first, then measure how far they protrude past the edge/back):
  - HDMI port + cable (or DP-to-HDMI adapter if at screen): `___ mm` on `___` side (left/right/back)
  - USB touch cable: `___ mm` on `___` side
  - 5 V power input (if used): `___ mm` on `___` side
  - 3.5 mm audio plug (if Hama E80 plugs into LCD per [setup-schematic.md](../docs/setup-schematic.md)): `___ mm` on `___` side
- **OSD button / switch positions** (if on side/back and must remain reachable): `___`
- **Rear mounting holes** (if screw-mounted instead of drop-in cradle): `___ × ___ mm` spacing, screw size `___`

### B. NVIDIA Jetson Orin Nano Developer Kit (P3766)

*(Vendor footprint is `100 × 79 mm`, ~`21–30 mm` tall depending on heatsink/feet.)*

- **Assembled `W × D × H`:** `___ × ___ × ___ mm` (include heatsink/fan, rubber feet, and any antennas/standoffs)
- **Port-side cable & adapter stick-out** (plug everything in and measure minimum safe bend radius):
  - 19 V DC barrel plug: `___ mm`
  - DisplayPort + **DP-to-HDMI adapter + HDMI plug**: `___ mm`
  - USB-A plugs (OAK-D Lite + LCD touch + speaker/DAC if used): `___ mm`
  - USB-C / Ethernet (if used): `___ mm`
- **Must stay unobstructed:**
  - Top fan intake clearance: `___ mm` (e.g. open mesh / grille above heatsink)
  - Side/rear microSD slot access: yes / no
  - Power / reset / recovery header access: yes / no
- **Mounting preference:**
  - [ ] Rest on rubber feet inside a walled bay/tray
  - [ ] Screw standoffs (confirm hole `X × Y` spacing: `___ × ___ mm`)

### C. Optional attached parts (fill only if mounted on the hub)

- **OAK-D Lite (`A00483`)** *(vendor spec: `91 × 28 × 17.5 mm`, 1/4"-20 tripod hole on bottom, 75 mm VESA M4 on back)*:
  - Actual `W × H × D`: `___ × ___ × ___ mm`
  - USB-C cable stick-out: `___ mm` on `___` side
  - Desired tilt angle: `___ °`
- **Sandberg Travel Powerbank 20000 PD65W** *(vendor spec: ~`100 × 63.5 × 31.7 mm`)*:
  - Actual `L × W × D`: `___ × ___ × ___ mm`
  - USB-C / USB-A plug stick-out: `___ mm`
- **Hama Stereo Speaker E80 (`00057139`)** *(vendor spec: `70 × 145 × 67 mm` per speaker)*:
  - Actual `W × H × D` (per speaker): `___ × ___ × ___ mm`
