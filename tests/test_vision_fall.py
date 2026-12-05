"""T-07: camera fall detection on synthetic box sequences (no camera). 10 fps, 4:3 image."""
from types import SimpleNamespace as D

from hub.messages import FallEvent
from vision.fall import CameraFallDetector
from vision.oak import OakPresence

DT = 0.1


def box(cx, ymax, h, ratio):
    """Box with the given real height/width ratio (aspect 4/3), bottom edge at ymax, centre x cx."""
    w = h / ratio * (4 / 3)  # the detector divides the normalised width by the aspect: ratio = h / (w / aspect)
    return (cx - w / 2, ymax - h, cx + w / 2, ymax)


STAND = box(0.5, 0.85, 0.6, 2.5)   # upright, ratio 2.5
LYING = box(0.5, 0.85, 0.2, 0.5)   # on the floor: low, wide
SIT = box(0.5, 0.85, 0.4, 1.4)
BEND = box(0.5, 0.85, 0.4, 1.0)


def feed(det, seq, t0=0.0, dist=None):
    """seq: [(seconds, box or None)] -> list of (ts, confidence) fires."""
    out, t = [], t0
    for secs, b in seq:
        for _ in range(round(secs / DT)):
            c = det.update(t, b, dist)
            if c is not None:
                out.append((round(t, 1), c))
            t += DT
    return out


def test_fall_fires_once_after_the_stillness():
    d = CameraFallDetector()
    fires = feed(d, [(3, STAND), (0.3, box(0.5, 0.85, 0.4, 1.1)), (3, LYING)] + [(5, LYING)])
    assert len(fires) == 1
    ts, conf = fires[0]
    assert 5.0 <= ts <= 5.6 and 0.6 <= conf <= 0.9  # about 2 s after lying (3.3) + settle


def test_clearer_fall_is_more_confident():
    soft = feed(CameraFallDetector(), [(3, box(0.5, 0.85, 0.5, 1.5)), (3, box(0.5, 0.85, 0.27, 0.88))])
    hard = feed(CameraFallDetector(), [(3, STAND), (3, LYING)])
    assert soft and hard and soft[0][1] < hard[0][1] <= 0.9


def test_sitting_down_and_bending_do_not_fire():
    assert feed(CameraFallDetector(), [(3, STAND), (10, SIT)]) == []
    assert feed(CameraFallDetector(), [(3, STAND), (10, BEND)]) == []


def test_bending_over_and_standing_up_again():
    deep = box(0.5, 0.85, 0.3, 0.8)  # a deep bend that dips under the lying ratio
    assert feed(CameraFallDetector(), [(3, STAND), (1.5, deep), (3, STAND), (1.5, deep), (3, STAND)]) == []


def test_lying_then_getting_up_within_two_seconds_does_not_fire():
    assert feed(CameraFallDetector(), [(3, STAND), (1.0, LYING), (3, STAND)]) == []


def test_still_moving_while_down_does_not_fire():
    seq = [(3, STAND)] + [(0.5, box(0.2 + 0.1 * i, 0.85, 0.2, 0.5)) for i in range(8)]
    assert feed(CameraFallDetector(), seq) == []


def test_walking_out_of_view_does_not_fire():
    seq = [(3, STAND)]
    for i in range(5):  # walks right, box gets clipped by the edge, then gone
        seq.append((0.2, box(0.7 + 0.08 * i, 0.85, 0.6, 2.5 - 0.4 * i)))
    seq += [(0.2, (0.93, 0.25, 1.0, 0.85)), (5, None)]
    assert feed(CameraFallDetector(), seq) == []


def test_far_small_person_does_not_fire():
    far_up, far_lying = box(0.5, 0.5, 0.2, 2.5), box(0.5, 0.5, 0.07, 0.5)
    assert feed(CameraFallDetector(), [(3, far_up), (6, far_lying)]) == []
    assert feed(CameraFallDetector(), [(3, box(0.5, 0.5, 0.2, 2.5)), (6, box(0.5, 0.5, 0.1, 0.5))]) == []


def test_edge_clipped_box_does_not_fire():
    clipped = (0.2, 0.7, 0.6, 1.0)  # lying but touching the bottom of the image
    assert feed(CameraFallDetector(), [(3, STAND), (6, clipped)]) == []


def test_someone_lying_from_the_start_does_not_fire():
    assert feed(CameraFallDetector(), [(10, LYING)]) == []


def test_walking_away_shrinks_the_box_but_with_depth_it_is_no_fall():
    """Person walks away from 2 m to 5 m and turns sideways: height 0.6 -> 0.24, ratio under 0.9 never happens
    with a real body, but even with a bad ratio the real height (box height times depth) did not shrink."""
    d = CameraFallDetector()
    fires = feed(d, [(3, box(0.5, 0.85, 0.6, 2.5))], dist=2.0)
    fires += feed(d, [(6, box(0.5, 0.6, 0.24, 0.85))], t0=3.0, dist=5.0)
    assert fires == []


def test_cooldown_then_a_second_fall_fires_again():
    d = CameraFallDetector()
    seq = [(3, STAND), (6, LYING)]
    first = feed(d, seq)
    assert len(first) == 1
    again = feed(d, [(2, STAND), (6, LYING)], t0=9.0)  # 2 s of standing, still inside the 20 s cooldown
    assert again == []
    later = feed(d, [(3, STAND), (6, LYING)], t0=40.0)
    assert len(later) == 1


def test_oak_presence_publishes_a_camera_fall_event(monkeypatch):
    import vision.oak as oak_mod

    events, clock = [], [1000.0]
    monkeypatch.setattr(oak_mod.time, "time", lambda: clock[0])
    oak = OakPresence(events.append)
    for i in range(90):
        b = STAND if i < 30 else LYING
        det = D(label=0, confidence=0.9, xmin=b[0], ymin=b[1], xmax=b[2], ymax=b[3], spatialCoordinates=D(z=0))
        oak._on_detections([det], 0, events.append)
        clock[0] += DT
    falls = [e for e in events if isinstance(e, FallEvent)]
    assert len(falls) == 1 and falls[0].source == "camera"
