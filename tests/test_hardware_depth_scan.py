"""Depth scan maths on a synthetic box seen by a tilted camera (no OAK-D needed)."""
import importlib.util
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("depth_scan", os.path.join(HERE, "..", "hardware", "depth_scan.py"))
ds = importlib.util.module_from_spec(spec)
sys.modules["depth_scan"] = ds  # dataclasses look their module up here
spec.loader.exec_module(ds)


@pytest.mark.parametrize("size", [(100.0, 79.0, 30.0), (192.0, 116.0, 18.0), (91.0, 28.0, 17.5)])
def test_measures_box_within_a_few_mm(size):
    frames = [ds.mock_scene(size, seed=k)[0] for k in range(5)]
    _, _, K = ds.mock_scene(size, seed=0)
    depth = ds.median_depth(frames)
    pts, _ = ds.depth_to_points(depth, K, step=2)
    plane = ds.fit_plane(pts)
    assert plane is not None and plane.rms < 3
    m, _, _ = ds.analyse(depth, K, plane, 2.0, 4.0, 200, 1200)[0]
    assert abs(m.width - size[0]) < 4
    assert abs(m.depth - size[1]) < 4
    assert abs(m.height - size[2]) < 3


def test_empty_table_measures_nothing():
    depth, _, K = ds.mock_scene((0.001, 0.001, 0.001), seed=1)
    pts, _ = ds.depth_to_points(depth, K, step=2)
    plane = ds.fit_plane(pts)
    assert ds.analyse(depth, K, plane, 2.0, 4.0, 200, 1200)[0] is None


def test_headless_capture_writes_files(tmp_path):
    ds.main(["--mock", "--headless", "--name", "box", "--frames", "5", "--out", str(tmp_path)])
    (folder,) = tmp_path.iterdir()
    assert {p.name for p in folder.iterdir()} == {"model.stl", "cloud.ply", "dims.json", "preview.png"}
    dims = json.loads((folder / "dims.json").read_text())["measured_mm"]
    assert abs(dims["width"] - 100) < 4 and abs(dims["height"] - 30) < 3
    stl = (folder / "model.stl").read_bytes()
    n = int.from_bytes(stl[80:84], "little")
    assert n > 0 and len(stl) == 84 + 50 * n
