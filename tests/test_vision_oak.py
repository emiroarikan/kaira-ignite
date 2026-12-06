from types import SimpleNamespace as D

from vision.oak import OakPresence


def det(label, conf, xmin, xmax, ymin=0.2, ymax=0.8):
    return D(label=label, confidence=conf, xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax)


def test_follows_the_biggest_person_and_ignores_the_rest():
    oak = OakPresence(lambda ev: None)
    assert oak._pick([], 0) is None
    assert oak._pick([det(56, 0.9, 0.0, 0.2)], 0) is None  # a chair
    assert oak._pick([det(0, 0.3, 0.0, 0.2)], 0) is None  # not sure enough
    far, near = det(0, 0.8, 0.8, 0.9, 0.4, 0.6), det(0, 0.7, 0.0, 0.4)
    assert abs(oak._pick([far, near], 0) - (-0.6)) < 1e-9  # the near one, left half of the image


def test_no_camera_does_not_switch_off_the_depth_pipeline(monkeypatch):
    import depthai as dai
    import pytest

    monkeypatch.setattr(dai.Device, "getAllAvailableDevices", staticmethod(lambda: []))
    oak = OakPresence(lambda ev: None)
    with pytest.raises(RuntimeError, match="no OAK camera"):
        oak._detect(lambda ev: None)
    assert oak.spatial  # a camera plugged in later still gets stereo depth


def test_the_fall_detector_takes_the_networks_frame_shape():
    oak = OakPresence(lambda ev: None)
    oak.note_frame_shape(512, 288)            # a 16:9 network input
    assert abs(oak.fall.aspect - 512 / 288) < 1e-9
    oak.note_frame_shape(0, 0)                # nonsense is ignored
    assert abs(oak.fall.aspect - 512 / 288) < 1e-9


def test_no_preview_drawing_while_nobody_watches():
    class Frame:
        def getSequenceNum(self): return 7
        def getWidth(self): return 512
        def getHeight(self): return 288
        def getCvFrame(self): raise AssertionError("drew a frame nobody watches")

    oak = OakPresence(lambda ev: None, preview=True)
    oak.wanted = lambda: False
    oak._draw(D(tryGetAll=lambda: [Frame()]), D(getSequenceNum=lambda: 7, detections=[]), 0)
    assert oak.latest_jpeg is None and abs(oak.fall.aspect - 512 / 288) < 1e-9  # the shape is still read


def test_context_frame_is_available_without_preview_and_expires(monkeypatch):
    import numpy as np

    tick = [1.0]
    monkeypatch.setattr("vision.oak.time.monotonic", lambda: tick[0])
    frame = D(
        getSequenceNum=lambda: 7,
        getWidth=lambda: 8,
        getHeight=lambda: 8,
        getCvFrame=lambda: np.zeros((8, 8, 3), dtype=np.uint8),
    )
    oak = OakPresence(lambda ev: None, preview=True)
    oak.wanted = lambda: False
    oak.capture_context = True
    oak._draw(D(tryGetAll=lambda: [frame]), D(getSequenceNum=lambda: 7), 0)
    assert oak.context_frame().startswith(b"\xff\xd8") and oak.latest_jpeg is None
    tick[0] = 4.0
    assert oak.context_frame() is None
