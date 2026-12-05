from types import SimpleNamespace as D

from hub.messages import PresenceEvent, SceneSnapshot
from vision.oak import OakPresence, Throttle, box_text, distance_m, label_name, seen_objects

LABELS = ["person", "chair", "cup"]


def det(label, conf, xmin, xmax, z=None, ymin=0.2, ymax=0.8):
    d = D(label=label, confidence=conf, xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax)
    if z is not None:
        d.spatialCoordinates = D(x=0.0, y=0.0, z=z)
    return d


def test_distance_comes_from_z_in_mm_and_is_none_without_depth():
    assert distance_m(det(0, 0.9, 0, 1, z=1530)) == 1.53
    assert distance_m(det(0, 0.9, 0, 1, z=0)) is None  # the stereo camera had no reading
    assert distance_m(det(0, 0.9, 0, 1)) is None       # plain 2D detection
    assert distance_m(det(0, 0.9, 0, 1, z=float("nan"))) is None


def test_label_names_come_from_the_class_list():
    assert label_name(det(2, 0.9, 0, 1), LABELS) == "cup"
    assert label_name(D(label=9, labelName="vase"), LABELS) == "vase"
    assert label_name(D(label=9), []) == "9"


def test_seen_objects_filters_by_confidence_and_has_camera_x():
    dets = [det(1, 0.9, 0.0, 0.4, z=2100), det(2, 0.49, 0.5, 0.6, z=900), det(0, 0.7, 0.6, 1.0)]
    objs = seen_objects(dets, LABELS, 0.5)
    assert [(o.label, o.confidence, o.x, o.distance_m) for o in objs] == [
        ("chair", 0.9, -0.6, 2.1), ("person", 0.7, 0.6, None)]


def test_box_text():
    assert box_text("cup", 0.83, 1.234) == "cup 83% 1.2 m"
    assert box_text("cup", 0.83, None) == "cup 83%"


def test_throttle_lets_one_through_per_period():
    t = Throttle(1.0)
    assert [t.due(x) for x in (0.0, 0.2, 0.9, 1.0, 1.5, 2.1)] == [True, False, False, True, False, True]


def test_detections_become_a_presence_event_with_distance_and_a_snapshot_per_second(monkeypatch):
    out = []
    oak = OakPresence(out.append, smooth=0.0)
    oak._labels = LABELS
    now = [100.0]
    monkeypatch.setattr("vision.oak.time.time", lambda: now[0])
    dets = [det(0, 0.9, 0.0, 0.4, z=2000), det(0, 0.8, 0.8, 0.9, z=3500), det(2, 0.8, 0.5, 0.6, z=1000)]
    oak._on_detections(dets, 0, out.append)
    assert [type(m) for m in out] == [PresenceEvent, SceneSnapshot]
    assert (out[0].x, out[0].distance_m) == (-0.6, 2.0)  # the bigger, nearer person box
    assert [(o.label, o.distance_m) for o in out[1].objects] == [("person", 2.0), ("person", 3.5), ("cup", 1.0)]
    now[0] = 100.3
    oak._on_detections(dets, 0, out.append)
    assert [type(m) for m in out] == [PresenceEvent, SceneSnapshot, PresenceEvent]  # no second snapshot yet
    now[0] = 101.2
    oak._on_detections([det(1, 0.9, 0.0, 0.2)], 0, out.append)
    assert isinstance(out[-1], SceneSnapshot) and out[-1].objects[0].distance_m is None  # nobody: no presence
    assert len(out) == 4
