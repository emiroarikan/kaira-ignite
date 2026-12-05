"""Rough 3D scans and sizes of parts with the OAK-D Lite depth camera (T-10 helper).

Put a part (Jetson, screen, speaker...) on a clear table, point the OAK-D Lite down at it from about
40-50 cm, and the app finds the table plane, measures the part above it (width x depth x height in mm)
and saves a rough model you can import into Blender as a size reference.

    python hardware/depth_scan.py                    # live, needs the OAK-D Lite
    python hardware/depth_scan.py --mock             # synthetic part, no camera (checks the maths)
    python hardware/depth_scan.py --name jetson      # files are named after the part

Keys in the live window:
    t       re-fit the table (do it once with the table empty, or whenever the camera moves)
    space   capture: median of --frames depth frames, then save the files below
    q, Esc  quit

Each capture writes hardware/scans/<name>_<time>/ (gitignored):
    model.stl    closed height-field mesh in mm, table frame: Z up, part centred, sides along X and Y.
                 Only what the camera sees from above: overhangs and the underside are filled straight down.
    cloud.ply    the part's points (grey from the right mono camera), same frame, for Blender or MeshLab
    dims.json    width, depth, height (mm), plane fit error, settings; copy these into the enclosure script
    preview.png  what the camera saw with the footprint drawn

Accuracy: stereo depth at 45 cm is a few mm, edges are rounded off and thin parts (cables, ports)
vanish. Good for "is it 100 or 110 mm", not for press fits. Check one known box first.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import time
import warnings
from dataclasses import asdict, dataclass

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "scans")
W, H = 640, 480  # OV7251 mono cameras' native size, so the intrinsics need no cropping guesswork


# ---------------------------------------------------------------- geometry (pure numpy, tested)
def depth_to_points(depth_mm: np.ndarray, K: np.ndarray, step: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Depth image (mm, 0 = no data) -> (N x 3 camera-frame points in mm, N pixel indices)."""
    d = depth_mm[::step, ::step].astype(np.float32)
    v, u = np.mgrid[0 : depth_mm.shape[0] : step, 0 : depth_mm.shape[1] : step]
    ok = d > 0
    z = d[ok]
    x = (u[ok] - K[0, 2]) * z / K[0, 0]
    y = (v[ok] - K[1, 2]) * z / K[1, 1]
    idx = v[ok] * depth_mm.shape[1] + u[ok]
    return np.stack([x, y, z], axis=1), idx


@dataclass
class Plane:
    n: np.ndarray  # unit normal, points towards the camera
    d: float       # n . p + d = height of p above the plane (mm)
    rms: float     # fit error of the inliers (mm)
    inliers: float # share of the points that lie on it

    def height(self, pts: np.ndarray) -> np.ndarray:
        return pts @ self.n + self.d


def fit_plane(pts: np.ndarray, tol: float = 4.0, iters: int = 300, seed: int = 0) -> Plane | None:
    """RANSAC for the biggest plane (the table), then a least-squares refit on its inliers."""
    if len(pts) < 100:
        return None
    rng = np.random.default_rng(seed)
    sample = pts[rng.choice(len(pts), min(len(pts), 6000), replace=False)]
    best, best_count = None, 0
    for _ in range(iters):
        a, b, c = sample[rng.choice(len(sample), 3, replace=False)]
        n = np.cross(b - a, c - a)
        norm = np.linalg.norm(n)
        if norm < 1e-6:
            continue
        n /= norm
        count = int(np.count_nonzero(np.abs(sample @ n - n @ a) < tol))
        if count > best_count:
            best, best_count = (n, -n @ a), count
    if best is None:
        return None
    n, d = best
    on = pts[np.abs(pts @ n + d) < tol]
    centroid = on.mean(axis=0)
    _, _, vt = np.linalg.svd(on - centroid, full_matrices=False)
    n = vt[2]
    if n @ (-centroid) < 0:  # the camera is at the origin and must be on the positive side
        n = -n
    d = float(-n @ centroid)
    rms = float(np.sqrt(np.mean((on @ n + d) ** 2)))
    return Plane(n=n, d=d, rms=rms, inliers=len(on) / len(pts))


def table_frame(plane: Plane) -> np.ndarray:
    """3x3 rows (x, y, z): x is the camera's x laid flat on the table, z is the plane normal (up)."""
    z = plane.n
    x = np.array([1.0, 0.0, 0.0]) - z[0] * z
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return np.stack([x, y, z])


@dataclass
class Measurement:
    width: float   # long side of the footprint (mm)
    depth: float   # short side (mm)
    height: float  # 98th percentile of the height above the table (mm)
    angle: float   # footprint rotation on the table (deg)
    points: int


def measure(pts_table: np.ndarray, cell: float = 2.0, min_h: float = 4.0, min_area_mm2: float = 400.0):
    """Points in the table frame -> (Measurement, height grid, grid origin) for the biggest part on the table.

    Points lower than min_h count as table. Returns None when nothing stands on the table.
    """
    obj = pts_table[(pts_table[:, 2] > min_h) & (pts_table[:, 2] < 600)]
    if len(obj) < 50:
        return None
    lo = obj[:, :2].min(axis=0) - 3 * cell
    ij = np.floor((obj[:, :2] - lo) / cell).astype(int)
    gw, gh = ij.max(axis=0) + 4
    grid = np.zeros((gh, gw), np.float32)
    np.maximum.at(grid, (ij[:, 1], ij[:, 0]), obj[:, 2].astype(np.float32))

    mask = (grid > 0).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))   # holes between pixels
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))    # lone flying pixels
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n < 2:
        return None
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    if stats[biggest, cv2.CC_STAT_AREA] * cell * cell < min_area_mm2:
        return None
    mask = labels == biggest

    grid = cv2.medianBlur(grid, 3)                      # spikes at depth edges
    filled = grid.copy()
    for _ in range(6):                                  # empty cells inside the part take a neighbour's height
        hole = mask & (filled <= 0)
        if not hole.any():
            break
        filled[hole] = cv2.dilate(filled, np.ones((3, 3), np.uint8))[hole]
    filled[~mask] = 0
    filled[mask & (filled <= 0)] = min_h

    in_mask = mask[ij[:, 1], ij[:, 0]]                  # the part's own points, not the cell grid
    (_, _), (a, b), ang = cv2.minAreaRect(obj[in_mask, :2].astype(np.float32))
    if a < b:
        a, b, ang = b, a, ang + 90
    in_part = filled[mask]
    m = Measurement(width=float(a), depth=float(b), height=float(np.percentile(in_part, 98)),
                    angle=float(ang % 180), points=int(len(obj)))
    return m, filled, lo


def heightfield_stl(grid: np.ndarray, origin: np.ndarray, cell: float, path: str, centre: bool = True) -> int:
    """Write the height grid as a closed binary STL (mm) and return the triangle count.

    The top is a surface through the cell corners (each corner takes the highest neighbouring cell, so the
    outline stays crisp); its outer edges drop straight down to a flat bottom at z = 0. After merging equal
    vertices (Blender does it on import with Merge by Distance) every edge has exactly two faces.
    """
    gh, gw = grid.shape
    occ = grid > 0
    off = np.array(origin[:2], float)
    if centre:  # put the middle of the occupied cells at x = y = 0
        ys, xs = np.nonzero(occ)
        off = -np.array(((xs.min() + xs.max() + 1) / 2 * cell, (ys.min() + ys.max() + 1) / 2 * cell))
    pad = np.pad(grid, 1)
    corner_h = np.maximum.reduce([pad[:-1, :-1], pad[:-1, 1:], pad[1:, :-1], pad[1:, 1:]])  # (gh+1, gw+1)

    def top(i, j):
        return (off[0] + j * cell, off[1] + i * cell, float(corner_h[i, j]))

    def bot(i, j):
        return (off[0] + j * cell, off[1] + i * cell, 0.0)

    tris = []
    for i, j in zip(*np.nonzero(occ)):
        a, b, c, d = (i, j), (i, j + 1), (i + 1, j + 1), (i + 1, j)  # counter-clockwise seen from above
        tris += [(top(*a), top(*b), top(*c)), (top(*a), top(*c), top(*d))]
        tris += [(bot(*a), bot(*c), bot(*b)), (bot(*a), bot(*d), bot(*c))]
        # a wall on every side whose neighbour is empty, walking the outline counter-clockwise
        for (ni, nj), (p, q) in (((i - 1, j), (a, b)), ((i, j + 1), (b, c)),
                                 ((i + 1, j), (c, d)), ((i, j - 1), (d, a))):
            if not (0 <= ni < gh and 0 <= nj < gw and occ[ni, nj]):
                tris += [(bot(*p), bot(*q), top(*q)), (bot(*p), top(*q), top(*p))]
    arr = np.array(tris, np.float32)
    nrm = np.cross(arr[:, 1] - arr[:, 0], arr[:, 2] - arr[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
    rec = np.zeros(len(arr), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = nrm, arr
    with open(path, "wb") as f:
        f.write(b"KAIRA depth_scan height field, mm".ljust(80, b" "))
        f.write(struct.pack("<I", len(arr)))
        f.write(rec.tobytes())
    return len(arr)

def write_ply(path: str, pts: np.ndarray, grey: np.ndarray | None = None) -> None:
    """Binary point cloud with optional grey colour."""
    rec = np.zeros(len(pts), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
                                    ("r", "u1"), ("g", "u1"), ("b", "u1")])
    rec["x"], rec["y"], rec["z"] = pts[:, 0], pts[:, 1], pts[:, 2]
    g = grey if grey is not None else np.full(len(pts), 200, np.uint8)
    rec["r"] = rec["g"] = rec["b"] = g
    head = ("ply\nformat binary_little_endian 1.0\n"
            f"element vertex {len(pts)}\n"
            "property float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n")
    with open(path, "wb") as f:
        f.write(head.encode())
        f.write(rec.tobytes())


# ---------------------------------------------------------------- frame sources
def mock_scene(size=(100.0, 79.0, 30.0), cam_height=450.0, tilt_deg=20.0, yaw_deg=15.0, noise=1.5, seed=None):
    """Synthetic depth of a box on a table, seen by a tilted camera. Returns (depth mm uint16, grey, K)."""
    rng = np.random.default_rng(seed)
    K = np.array([[450.0, 0, W / 2], [0, 450.0, H / 2], [0, 0, 1]])
    v, u = np.mgrid[0:H, 0:W].astype(np.float64)
    rays = np.stack([(u - K[0, 2]) / K[0, 0], (v - K[1, 2]) / K[1, 1], np.ones_like(u)], -1)
    t = np.radians(tilt_deg)
    # world: table is z=0; camera at height cam_height looks down, tilted forward by tilt_deg
    # columns: camera x (right), y (down in the image), z (forward) in world coordinates
    R = np.array([[1, 0, 0], [0, -np.cos(t), np.sin(t)], [0, -np.sin(t), -np.cos(t)]])
    cam = np.array([0.0, -cam_height * np.tan(t), cam_height])
    dirs = rays @ R.T
    with np.errstate(divide="ignore"):
        tt = -cam[2] / dirs[..., 2]                  # ray hits the table (z = 0)
    best = np.where(tt > 0, tt, np.inf)
    # box (axis-aligned slabs after rotating the world by -yaw), centred at the origin
    yaw = np.radians(yaw_deg)
    Rz = np.array([[np.cos(yaw), np.sin(yaw), 0], [-np.sin(yaw), np.cos(yaw), 0], [0, 0, 1]])
    o, dd = Rz @ cam, dirs @ Rz.T
    lo = np.array([-size[0] / 2, -size[1] / 2, 0.0])
    hi = np.array([size[0] / 2, size[1] / 2, size[2]])
    with np.errstate(divide="ignore", invalid="ignore"):
        t1, t2 = (lo - o) / dd, (hi - o) / dd
    tmin = np.nanmax(np.minimum(t1, t2), axis=-1)
    tmax = np.nanmin(np.maximum(t1, t2), axis=-1)
    hit = (tmax >= tmin) & (tmin > 0)
    best = np.where(hit & (tmin < best), tmin, best)
    z_cam = best * rays[..., 2]
    z_cam = z_cam + rng.normal(0, noise * (z_cam / 450) ** 2, z_cam.shape)
    depth = np.where(np.isfinite(z_cam) & (z_cam < 2000), z_cam, 0).astype(np.uint16)
    depth[rng.random(depth.shape) < 0.03] = 0       # stereo dropouts
    grey = np.where(hit, 200, 90).astype(np.uint8)
    return depth, grey, K


class MockSource:
    def __init__(self, size):
        self.size = size

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self):
        time.sleep(1 / 15)
        return mock_scene(self.size)


class OakSource:
    """Depth aligned to the rectified right mono camera, plus that camera's grey image."""

    def __init__(self, near: bool):
        self.near = near

    def __enter__(self):
        import depthai as dai  # only here, so --mock and the tests run without a camera

        self.p = dai.Pipeline()
        p = self.p
        left = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
        right = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
        stereo = p.create(dai.node.StereoDepth)
        left.requestOutput((W, H)).link(stereo.left)
        right.requestOutput((W, H)).link(stereo.right)
        stereo.setDepthAlign(dai.StereoDepthConfig.AlgorithmControl.DepthAlign.RECTIFIED_RIGHT)
        stereo.setLeftRightCheck(True)
        stereo.setSubpixel(True)
        if self.near:
            stereo.setExtendedDisparity(True)  # down to ~20 cm instead of ~35 cm, a bit noisier
        self.q_depth = stereo.depth.createOutputQueue(maxSize=4, blocking=False)
        self.q_grey = stereo.rectifiedRight.createOutputQueue(maxSize=4, blocking=False)
        p.start()
        calib = p.getDefaultDevice().readCalibration()
        self.K = np.array(calib.getCameraIntrinsics(dai.CameraBoardSocket.CAM_C, W, H))
        self.grey = np.zeros((H, W), np.uint8)
        return self

    def __exit__(self, *a):
        self.p.stop()

    def read(self):
        d = self.q_depth.get()
        g = self.q_grey.tryGet()
        if g is not None:
            self.grey = g.getCvFrame()
        return d.getFrame(), self.grey, self.K


# ---------------------------------------------------------------- app
def analyse(depth, K, plane, cell, min_h, near_mm, far_mm):
    d = depth.copy()
    d[(d < near_mm) | (d > far_mm)] = 0
    pts, idx = depth_to_points(d, K)
    if plane is None:
        return None, pts, idx, None
    R = table_frame(plane)
    pt = pts @ R.T
    pt[:, 2] = plane.height(pts)
    return measure(pt, cell=cell, min_h=min_h), pts, idx, pt


def draw(grey, depth, K, plane, res, pts_table, idx, far_mm):
    vis = cv2.applyColorMap(cv2.convertScaleAbs(np.clip(depth, 0, far_mm), alpha=255 / far_mm), cv2.COLORMAP_JET)
    vis[depth == 0] = 0
    left = cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR) if grey.ndim == 2 else grey
    if res is not None and pts_table is not None:
        m = res[0]
        on = pts_table[:, 2] > 4
        ys, xs = np.divmod(idx[on], depth.shape[1])
        left[ys, xs] = (0.5 * left[ys, xs] + (0, 110, 0)).astype(np.uint8)
        lines = [f"W {m.width:5.0f} mm", f"D {m.depth:5.0f} mm", f"H {m.height:5.0f} mm"]
    elif plane is None:
        lines = ["no table found", "point down at a clear table, press t"]
    else:
        lines = ["table ok, nothing on it"]
    if plane is not None:
        lines.append(f"table fit {plane.rms:.1f} mm")
    for k, s in enumerate(lines):
        cv2.putText(left, s, (12, 30 + 28 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    cv2.putText(left, "t table  space capture  q quit", (12, H - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (200, 200, 200), 1)
    return np.hstack([left, vis])


def save_capture(name, depth, grey, K, plane, args):
    res, pts, idx, pt = analyse(depth, K, plane, args.cell, args.min_h, args.near_mm, args.far_mm)
    if res is None:
        print("capture: nothing measured, not saved")
        return None
    m = res[0]
    folder = os.path.join(args.out, f"{name}_{time.strftime('%Y%m%d-%H%M%S')}")
    os.makedirs(folder, exist_ok=True)
    # turn the table frame so the footprint's long side runs along X, then grid again for the STL
    a = np.radians(-m.angle)
    rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    pt = pt.copy()
    pt[:, :2] = pt[:, :2] @ rot.T
    _, grid, origin = measure(pt, cell=args.cell, min_h=args.min_h)
    tri = heightfield_stl(grid, origin, args.cell, os.path.join(folder, "model.stl"))
    on = pt[:, 2] > args.min_h
    obj = pt[on].copy()
    obj[:, :2] -= (obj[:, :2].min(axis=0) + obj[:, :2].max(axis=0)) / 2
    g = grey.reshape(-1)[idx[on]] if grey.ndim == 2 else None
    write_ply(os.path.join(folder, "cloud.ply"), obj, g)
    info = {"name": name, "measured_mm": {k: round(v, 1) for k, v in asdict(m).items() if k != "points"},
            "points": m.points, "table_fit_rms_mm": round(plane.rms, 2), "cell_mm": args.cell,
            "frames": args.frames, "min_height_mm": args.min_h, "stl_triangles": tri,
            "note": "model.stl and cloud.ply: mm, Z up from the table, long side along X, centred on X and Y"}
    with open(os.path.join(folder, "dims.json"), "w") as f:
        json.dump(info, f, indent=2)
    cv2.imwrite(os.path.join(folder, "preview.png"), draw(grey, depth, K, plane, res, pt, idx, args.far_mm))
    print(f"saved {folder}: W {m.width:.0f} x D {m.depth:.0f} x H {m.height:.0f} mm")
    return folder, m


def median_depth(frames: list[np.ndarray]) -> np.ndarray:
    """Per-pixel median of the valid readings; pixels valid in under half the frames become 0."""
    st = np.stack(frames).astype(np.float32)
    st[st == 0] = np.nan
    valid = np.sum(~np.isnan(st), axis=0) >= len(frames) / 2
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN pixels, handled by `valid`
        med = np.nanmedian(st, axis=0)
    return np.where(valid, med, 0).astype(np.uint16)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="part", help="name for the saved files")
    ap.add_argument("--mock", action="store_true", help="synthetic 100 x 79 x 30 mm box, no camera")
    ap.add_argument("--mock-size", type=float, nargs=3, default=(100.0, 79.0, 30.0), metavar=("W", "D", "H"))
    ap.add_argument("--near", action="store_true", help="extended disparity: works from ~20 cm, noisier")
    ap.add_argument("--frames", type=int, default=15, help="depth frames averaged (median) per capture")
    ap.add_argument("--cell", type=float, default=2.0, help="model grid size in mm")
    ap.add_argument("--min-h", type=float, default=4.0, help="lower points count as table (mm)")
    ap.add_argument("--near-mm", type=int, default=200)
    ap.add_argument("--far-mm", type=int, default=1200)
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--headless", action="store_true", help="no window: fit the table, capture once, quit")
    args = ap.parse_args(argv)

    src = MockSource(tuple(args.mock_size)) if args.mock else OakSource(args.near)
    with src:
        plane = None
        history: list[np.ndarray] = []
        if not args.headless:
            try:
                cv2.namedWindow("depth scan")
            except cv2.error:
                raise SystemExit("this OpenCV has no windows: pip install opencv-python, or use --headless")
        while True:
            depth, grey, K = src.read()
            history = (history + [depth])[-args.frames:]
            if plane is None and len(history) >= 3:
                pts, _ = depth_to_points(median_depth(history[-3:]), K, step=2)
                pts = pts[(pts[:, 2] > args.near_mm) & (pts[:, 2] < args.far_mm)]
                plane = fit_plane(pts)
                if plane is not None:
                    print(f"table: fit error {plane.rms:.1f} mm, {plane.inliers:.0%} of the points")
            if args.headless:
                if plane is not None and len(history) >= args.frames:
                    save_capture(args.name, median_depth(history), grey, K, plane, args)
                    return
                continue
            res, _, idx, pt = analyse(depth, K, plane, args.cell, args.min_h, args.near_mm, args.far_mm)
            cv2.imshow("depth scan", draw(grey, depth, K, plane, res, pt, idx, args.far_mm))
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("t"):
                plane, history = None, []
                print("re-fitting the table")
            if key == ord(" ") and plane is not None:
                frames = [depth] + [src.read()[0] for _ in range(args.frames - 1)]
                save_capture(args.name, median_depth(frames), grey, K, plane, args)
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
