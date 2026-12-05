"""Brain: describe and find from camera snapshots (T-19)."""
from earable.messages import EarableFeatures
from hub.brain import Brain, BrainConfig, age_words, direction_words, distance_words
from hub.messages import FallEvent, SceneSnapshot, SeenObject, SpeakRequest, StressEvent, UiAction, UiState

CFG = BrainConfig(baseline_s=10, baseline_min_samples=5, stress_hold_s=5, stress_intro_s=3,
                  recover_hold_s=3, cooldown_s=30, relax_s=20, greet_after_s=60)


def obj(label, x, d, conf=0.8):
    return SeenObject(label=label, confidence=conf, x=x, distance_m=d)


def kinds(out, cls):
    return [m for m in out if isinstance(m, cls)]


def last_ui(out):
    return kinds(out, UiState)[-1]


def spoken(out):
    return kinds(out, SpeakRequest)[-1].text


def with_baseline():
    b = Brain(CFG)
    for t in range(0, 13):
        b.handle(EarableFeatures(ts=t, hr_bpm=70, quality=0.95, motion_level=0.03))
        b.tick(t)
    assert b.baseline == 70
    return b


def test_words_for_direction_distance_and_age():
    assert [direction_words(x) for x in (-0.5, -0.2, 0.0, 0.2, 0.5)] == [
        "on your left", "a little to your left", "in front of you", "a little to your right", "on your right"]
    assert [distance_words(d) for d in (0.5, 0.9, 1.4, 1.9, 2.6, None)] == [
        "within arm's reach", "about one metre", "about one and a half metres", "about two metres",
        "about two and a half metres", None]
    assert [age_words(a) for a in (5, 60, 120, 600, 7200)] == [
        "just now", "a minute ago", "two minutes ago", "ten minutes ago", "over an hour ago"]


def test_describe_without_a_fresh_snapshot_is_honest():
    b = Brain(CFG)
    assert "eyes aren't ready" in spoken(b.handle(UiAction(ts=100, action="describe")))
    b.handle(SceneSnapshot(ts=100, objects=[obj("cup", 0.0, 1.0)]))
    out = b.handle(UiAction(ts=110, action="describe"))  # 10 s old
    assert "eyes aren't ready" in spoken(out) and b.mode == "ok"


def test_describe_speaks_in_viewer_coordinates_nearest_first_and_times_out():
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[
        obj("chair", 0.0, 2.0), obj("cup", 0.2, 0.6), obj("tv", -0.7, 3.0), obj("person", 0.0, 1.8),
        obj("cell phone", 0.1, 1.0, conf=0.3)]))  # the phone is not sure enough
    out = b.handle(UiAction(ts=101, action="describe"))
    ui = last_ui(out)
    assert b.mode == "describe" and ui.mode == "describe" and ui.expression == "listening"
    assert [o["label"] for o in ui.scene] == ["cup", "person", "chair", "tv"]
    assert ui.scene[0]["x"] == -0.2 and ui.scene[3]["x"] == 0.7  # mirrored
    text = spoken(out)
    assert text == ("I can see a cup a little to your left within arm's reach, someone in front of you about "
                    "two metres away, a chair in front of you about two metres away, and a television "
                    "on your right about three metres away.")
    assert ui.message == text
    assert b.tick(105)[-1].mode == "describe"
    ui = b.tick(113)[-1]  # describe_s = 12
    assert (ui.mode, ui.scene, ui.message) == ("ok", None, "I'm right here with you")


def test_describe_nothing_seen_and_nobody_in_view():
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[]))
    assert spoken(b.handle(UiAction(ts=101, action="describe"))) == "I can't see anything I recognise right now."
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[obj("apple", 0.0, None)]))
    text = spoken(b.handle(UiAction(ts=101, action="describe")))
    assert text.startswith("I can see an apple in front of you.") and "can't see anyone" in text


def test_find_needs_a_target_and_only_works_from_ok():
    b = Brain(CFG)
    assert spoken(b.handle(UiAction(ts=1, action="find"))) == "What would you like me to find?"
    assert b.mode == "ok"
    b.handle(UiAction(ts=2, action="relax"))
    assert b.handle(UiAction(ts=3, action="find", target="cup")) == []


def test_find_never_seen():
    b = Brain(CFG)
    out = b.handle(UiAction(ts=5, action="find", target="cell phone"))
    ui = last_ui(out)
    assert (ui.mode, ui.pointer, ui.expression) == ("find", None, "listening")
    assert spoken(out) == ("I haven't seen your phone yet. If you hold it up in front of me, "
                           "I'll remember where it is.")


def test_find_remembers_where_and_when_with_furniture_nearby():
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[obj("dining table", 0.3, 1.9), obj("cell phone", 0.5, 1.6),
                                             obj("cell phone", 0.9, 2.5)]))  # nearest one is remembered
    b.handle(SceneSnapshot(ts=130, objects=[obj("cup", -0.9, 3.0)]))  # the phone is not seen again
    out = b.handle(UiAction(ts=220, action="find", target="Phone"))  # alias, any case
    ui = last_ui(out)
    assert spoken(out) == ("Your phone is on your left, near the table, about one and a half metres from me. "
                           "I saw it two minutes ago.")
    assert (ui.mode, ui.expression) == ("find", "happy")
    assert ui.pointer == {"label": "cell phone", "x": -0.5, "distance_m": 1.6, "age_s": 120.0}
    assert ui.message == spoken(out)
    assert b.tick(231)[-1].mode == "find"
    after = b.tick(233)[-1]
    assert after.mode == "ok" and after.pointer is None


def test_find_ignores_unsure_detections_and_far_furniture_and_person():
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=10, objects=[obj("cup", 0.0, 1.0, conf=0.4), obj("chair", 0.0, 3.0),
                                            obj("remote", 0.1, 1.0), obj("person", 0.0, 1.0)]))
    assert last_ui(b.handle(UiAction(ts=11, action="find", target="cup"))).pointer is None
    b.handle(UiAction(ts=12, action="im_ok"))
    assert "near" not in spoken(b.handle(UiAction(ts=13, action="find", target="remote")))  # chair 2 m behind
    b.handle(UiAction(ts=14, action="im_ok"))
    assert "can't look for people" in spoken(b.handle(UiAction(ts=15, action="find", target="person")))


def test_looking_screens_end_on_im_ok_and_give_way_to_fall_call_and_stress():
    b = with_baseline()
    b.handle(SceneSnapshot(ts=20, objects=[obj("cup", 0.0, 1.0)]))
    b.handle(UiAction(ts=21, action="describe"))
    ui = last_ui(b.handle(UiAction(ts=22, action="im_ok")))
    assert (ui.mode, ui.scene) == ("ok", None)

    b.handle(UiAction(ts=23, action="find", target="cup"))
    assert b.mode == "find"
    assert last_ui(b.handle(FallEvent(ts=24, confidence=0.9, source="camera"))).mode == "fall_alert"

    b = with_baseline()
    b.handle(SceneSnapshot(ts=20, objects=[obj("cup", 0.0, 1.0)]))
    b.handle(UiAction(ts=21, action="describe"))
    out = []
    for t in range(22, 32):  # heart rate far above baseline while the scene is shown
        out += b.handle(EarableFeatures(ts=t, hr_bpm=110, quality=0.95, motion_level=0.03))
        out += b.tick(t)
    assert kinds(out, StressEvent) and b.mode in ("stress", "breathing")

    b = with_baseline()
    b.handle(UiAction(ts=21, action="find", target="cup"))
    assert last_ui(b.handle(UiAction(ts=22, action="call"))).mode == "calling"
