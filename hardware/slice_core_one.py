"""Slice the duo enclosure for the KIT Prusa Core One printers, ready to print (T-10).

    python hardware/slice_core_one.py                 # 0.4 high-flow nozzle (HF0.4)
    python hardware/slice_core_one.py --nozzle std    # plain 0.4 nozzle

Needs PrusaSlicer in /Applications (brew install --cask prusaslicer). Turns each STL into its print
orientation (shell face down, cover flat with the posts up), centres it on the 250 x 220 bed, and slices it
with Prusa's own Core One settings and Generic PLA, with automatic supports under every overhang
(--supports buildplate: only supports that stand on the sheet). Writes to hardware/print/ (gitignored):

    <part>_<nozzle>.bgcode   copy to the printer's USB stick and print
    <part>_<nozzle>.3mf      PrusaSlicer project with the same settings, to check or change on a laptop

and prints the time and weight. The organisers allow at most 10 h per print.

Why not --printer-profile: the PrusaSlicer 2.9 command line quietly falls back to a 200 x 200 default
printer when the profiles are not installed in a data folder. So this script reads the settings straight
from the profile file PrusaSlicer ships and resolves their `inherits` chain.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
STL = os.path.join(HERE, "enclosure", "duo", "stl")
OUT = os.path.join(HERE, "print")
APP = "/Applications/PrusaSlicer.app"
SLICER = os.path.join(APP, "Contents", "MacOS", "PrusaSlicer")
PROFILES = os.path.join(APP, "Contents", "Resources", "profiles", "PrusaResearch.ini")
BED_CENTRE = (125.0, 110.0)  # Core One bed is 250 x 220

# part: (degrees about X that put it in print orientation, print profile per nozzle)
# The STLs are in the station's frame, which leans back 10 degrees: +100 puts the face on the bed,
# -80 puts the cover's outer face on the bed with its posts up.
PARTS = {"shell": 100.0, "cover": -80.0}
NOZZLES = {
    "hf": ("Prusa CORE One HF0.4 nozzle", "Generic PLA @COREONE HF0.4",
           {"shell": "0.25mm SPEED @COREONE HF0.4", "cover": "0.25mm SPEED @COREONE HF0.4"}),
    "std": ("Prusa CORE One 0.4 nozzle", "Generic PLA @COREONE",
            {"shell": "0.20mm SPEED @COREONE 0.4", "cover": "0.20mm SPEED @COREONE 0.4"}),
}


def read_profiles(path: str) -> dict[tuple[str, str], dict[str, str]]:
    secs: dict[tuple[str, str], dict[str, str]] = {}
    cur = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            m = re.match(r"^\[(\w+):(.+)\]$", line)
            if m:
                cur = (m.group(1), m.group(2))
                secs[cur] = {}
            elif cur and "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                secs[cur][k.strip()] = v.strip()
    return secs


def resolve(secs, kind: str, name: str) -> dict[str, str]:
    """A preset with its `inherits` chain applied (parents first, later ones win)."""
    s = secs[(kind, name)]
    out: dict[str, str] = {}
    for parent in [p.strip() for p in s.get("inherits", "").split(";") if p.strip()]:
        out.update(resolve(secs, kind, parent))
    out.update({k: v for k, v in s.items() if k != "inherits"})
    return out


def write_config(secs, printer: str, print_: str, filament: str, path: str, everywhere: bool) -> None:
    cfg: dict[str, str] = {}
    for kind, name in (("printer", printer), ("print", print_), ("filament", filament)):
        r = resolve(secs, kind, name)
        for k in ("compatible_printers", "compatible_printers_condition", "compatible_prints",
                  "compatible_prints_condition", "renamed_from", "alias"):
            r.pop(k, None)
        cfg.update(r)
    cfg["support_material"] = "1"
    cfg["support_material_auto"] = "1"
    cfg["support_material_buildplate_only"] = "0" if everywhere else "1"
    with open(path, "w") as f:
        f.writelines(f"{k} = {v}\n" for k, v in cfg.items())


def orient(src: str, dst: str, deg: float) -> tuple[float, float, float]:
    """Rotate a binary STL about X, put it on the bed (z = 0) and centre it. Returns its size."""
    data = open(src, "rb").read()
    n = int.from_bytes(data[80:84], "little")
    rec = np.frombuffer(data[84:84 + 50 * n],
                        dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]).copy()
    a = math.radians(deg)
    rot = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]], np.float32)
    v = rec["v"].reshape(-1, 3) @ rot.T
    lo, hi = v.min(0), v.max(0)
    v -= np.array([(lo[0] + hi[0]) / 2 - BED_CENTRE[0], (lo[1] + hi[1]) / 2 - BED_CENTRE[1], lo[2]], np.float32)
    rec["v"] = v.reshape(-1, 3, 3)
    rec["n"] = rec["n"] @ rot.T
    with open(dst, "wb") as f:
        f.write(data[:84] + rec.tobytes())
    size = v.max(0) - v.min(0)
    return float(size[0]), float(size[1]), float(size[2])


def gcode_info(path: str) -> tuple[str, str]:
    """Time and weight from the (binary) G-code's metadata, which is stored as plain text."""
    text = open(path, "rb").read().decode("latin-1")
    t = re.search(r"estimated printing time \(normal mode\)=([^\n\r\x00]+)", text)
    g = re.search(r"filament used \[g\]=([\d.]+)", text)
    return (t.group(1).strip() if t else "?"), (g.group(1) if g else "?")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--supports", choices=("everywhere", "buildplate"), default="everywhere",
                    help="everywhere (default): auto supports under every overhang, inside the box too; "
                         "buildplate: only supports that stand on the sheet")
    ap.add_argument("--nozzle", choices=sorted(NOZZLES), default="hf",
                    help="hf: 0.4 high-flow (default), std: plain 0.4. Check the printer's nozzle")
    args = ap.parse_args(argv)
    if not os.path.exists(SLICER):
        print("PrusaSlicer not found: brew install --cask prusaslicer", file=sys.stderr)
        return 1
    os.makedirs(OUT, exist_ok=True)
    secs = read_profiles(PROFILES)
    printer, filament, prints = NOZZLES[args.nozzle]
    for part, deg in PARTS.items():
        oriented = os.path.join(OUT, f"{part}_oriented.stl")
        size = orient(os.path.join(STL, f"{part}.stl"), oriented, deg)
        cfg = os.path.join(OUT, f"{part}_{args.nozzle}.ini")
        write_config(secs, printer, prints[part], filament, cfg, args.supports == "everywhere")
        base = os.path.join(OUT, f"{part}_{args.nozzle}")
        for flag, ext in (("--export-gcode", ".bgcode"), ("--export-3mf", ".3mf")):
            res = subprocess.run([SLICER, "--load", cfg, "--dont-arrange", flag, "-o", base + ext, oriented],
                                 capture_output=True, text=True)
            if res.returncode != 0 or not os.path.exists(base + ext):
                print(res.stdout[-500:], res.stderr[-500:], file=sys.stderr)
                return 1
        os.remove(oriented)
        t, g = gcode_info(base + ".bgcode")
        print(f"{part}: {prints[part]}, {size[0]:.0f} x {size[1]:.0f} x {size[2]:.0f} mm, {t}, {g} g "
              f"-> {os.path.relpath(base, os.getcwd())}.bgcode / .3mf")
    return 0


if __name__ == "__main__":
    sys.exit(main())
