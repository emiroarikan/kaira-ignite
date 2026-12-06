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
        obj("person", 0.5, 2.5),  # the nearest person is "you" (located by the camera on the station); this one is not
        obj("cell phone", 0.1, 1.0, conf=0.3)]))  # the phone is not sure enough
    out = b.handle(UiAction(ts=101, action="describe"))
    ui = last_ui(out)
    assert b.mode == "describe" and ui.mode == "describe" and ui.expression == "listening"
    assert [o["label"] for o in ui.scene] == ["you", "cup", "chair", "person", "tv"]   # the map shows where you are
    assert ui.scene[0]["you"] and ui.scene[1]["x"] == -0.2 and ui.scene[4]["x"] == 0.7  # mirrored
    text = spoken(out)
    # You stand 1.8 m in front of the station, facing it: directions are from where YOU are, nearest to you first.
    assert text == ("I can see a chair behind you, within reach, someone behind you on the left, about two steps "
                    "away, a cup ahead of you, about two steps away, and a television behind you on the right, "
                    "about three steps away.")
    assert ui.message == text
    assert b.tick(105)[-1].mode == "describe"
    ui = b.tick(131)[-1]  # describe_s = 30 (the live map stays a while)
    assert (ui.mode, ui.scene, ui.message) == ("ok", None, "I'm right here with you")


def test_describe_nothing_seen_and_nobody_in_view():
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[]))
    assert spoken(b.handle(UiAction(ts=101, action="describe"))) == "I can't see anything I recognise right now."
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[obj("apple", 0.0, None)]))
    text = spoken(b.handle(UiAction(ts=101, action="describe")))
    # nobody located: say so, then directions as seen from the station
    assert text == "I can't see where you are, so imagine standing in front of me. I can see an apple in front of you."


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
    phone = b.world.best("cell phone")
    assert ui.pointer == {"label": "cell phone", "x": -0.5, "distance_m": 1.6, "age_s": 120.0,
                          "right_m": None, "forward_m": None, "guiding": False, "id": phone.id}
    target = [i for i in ui.scene if i.get("target")]           # the find screen shows the map, phone marked
    assert [i["id"] for i in target] == [phone.id] and target[0]["dep_m"] == 1.6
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


# ---- guided find: from where the person stands ----
import math  # noqa: E402

from hub import guide  # noqa: E402
from hub.messages import PresenceEvent  # noqa: E402

T = math.tan(math.radians(guide.HFOV_DEG) / 2)


def test_guide_geometry():
    assert guide.lateral_m(0.5, 2.0) == 0.5 * 2.0 * T


def test_guide_words():
    assert guide.steps_words(1.2, 0.6) == "about two small steps to your right and one step towards me"
    assert guide.steps_words(-0.6, 0.0) == "just to your left"
    assert guide.steps_words(0.0, 0.6) == "right in front of you"
    assert guide.steps_words(0.0, -0.6) == "about one step back, away from me"
    assert guide.steps_words(0.4, 0.1) == "just to your right"
    assert guide.steps_words(0.0, 1.9) == "about three steps towards me"


def guided_brain(person_x=0.0, person_d=2.5, t=100.0):
    """A phone at image x=-0.4 (the person's right), 1.0 m from the station, remembered; the person in view."""
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=t, objects=[obj("cell phone", -0.4, 1.0)]))
    b.handle(PresenceEvent(ts=t + 1, x=person_x, distance_m=person_d))
    return b


def test_first_guided_answer_is_relative_to_the_person():
    b = guided_brain()
    out = b.handle(UiAction(ts=102, action="find", target="phone"))
    # lateral_obj = -0.4*1.0*T = -0.27 -> right = +0.27 (under half a step); forward = 1.5 m = 2.5 steps, which rounds to two
    assert spoken(out) == "Your phone is about two steps towards me."
    p = last_ui(out).pointer
    assert p["guiding"] is True and p["forward_m"] == 1.5 and abs(p["right_m"] - 0.27) < 0.01
    assert b._guide is not None and last_ui(out).expression == "happy"


def test_guiding_updates_as_the_person_walks_and_finishes_close():
    b = guided_brain()
    b.handle(UiAction(ts=102, action="find", target="phone"))
    t = 102.0
    said = []
    # The person walks towards the station: 2.5 m -> 1.0 m, x constant at 0.
    for d in (2.5, 2.3, 2.0, 1.8, 1.5, 1.3, 1.1, 1.0, 1.0):
        t += 1.5
        b.handle(PresenceEvent(ts=t, x=0.0, distance_m=d))
        out = b.tick(t)
        said += [m.text for m in kinds(out, SpeakRequest)]
    assert any(s.startswith("A little") or "getting close" in s for s in said), said
    assert said[-1] == "You're right next to it now. Well done!"
    assert b._guide is None and b.mode == "find"
    # the happy ending stays on screen a while, then the find screen ends
    b.tick(t + CFG.find_s + 1)
    assert b.mode == "ok"


def test_no_update_when_the_person_stands_still_and_guiding_has_a_limit():
    b = guided_brain()
    b.handle(UiAction(ts=102, action="find", target="phone"))
    t = 102.0
    said = []
    while t < 102 + CFG.guide_max_s - 1:
        t += 1.0
        b.handle(PresenceEvent(ts=t, x=0.0, distance_m=2.5))  # not moving
        said += kinds(b.tick(t), SpeakRequest)
    assert said == [] and b.mode == "find"  # find_s (12 s) has long passed, guiding keeps the screen
    b.handle(PresenceEvent(ts=t + 2, x=0.0, distance_m=2.5))
    b.tick(t + 2)
    assert b.mode == "ok"  # guide_max_s over


def test_find_next_to_the_object_and_leaving_the_view():
    b = guided_brain(person_x=-0.4, person_d=1.2)  # right by it
    out = b.handle(UiAction(ts=102, action="find", target="phone"))
    assert "right next to you, you should be able to reach it" in spoken(out)
    assert b._guide is None and last_ui(out).pointer["guiding"] is False
    b = guided_brain()
    b.handle(UiAction(ts=102, action="find", target="phone"))
    b.tick(110)  # nobody seen for a while
    assert b._guide is None


def test_find_without_the_person_or_depth_keeps_the_station_answer():
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[obj("cell phone", -0.4, 1.0)]))
    out = b.handle(UiAction(ts=102, action="find", target="phone"))  # nobody in view
    assert spoken(out).startswith("Your phone is on your right")
    p = last_ui(out).pointer
    assert p["guiding"] is False and p["right_m"] is None and p["forward_m"] is None
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[obj("cell phone", -0.4, 1.0)]))
    b.handle(PresenceEvent(ts=101, x=0.0, distance_m=None))  # no depth
    assert spoken(b.handle(UiAction(ts=102, action="find", target="phone"))).startswith("Your phone is on your right")
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[obj("cell phone", -0.4, 1.0)]))
    b.handle(PresenceEvent(ts=101, x=0.0, distance_m=2.0))  # stale by the time of the question
    assert spoken(b.handle(UiAction(ts=110, action="find", target="phone"))).startswith("Your phone is on your right")


def test_find_is_honest_about_things_the_camera_cannot_recognise():
    b = Brain(CFG)
    out = b.handle(UiAction(ts=100, action="find", target="keys"))
    assert "can't recognise your keys" in spoken(out) and b.mode == "ok"


def test_thanks_on_a_describe_screen_does_not_block_a_stress_alert():
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[obj("cup", 0.0, 1.0)]))
    b.handle(UiAction(ts=101, action="describe"))
    b.handle(UiAction(ts=102, action="im_ok"))
    assert b._cooldown_until <= 102


def test_live_map_follows_the_room_and_says_when_something_moved():
    b = Brain(CFG)
    for t in range(100, 104):
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.0, 1.5), obj("chair", -0.5, 2.5)]))
    b.handle(UiAction(ts=104, action="describe"))
    cup_id = next(i["id"] for i in b.tick(104)[-1].scene if i["label"] == "cup")
    out = []
    for t in range(105, 110):  # the cup is slid half a metre to the side and stays there
        out += b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.5, 1.5), obj("chair", -0.5, 2.5)]))
    assert "The cup has moved." in [m.text for m in kinds(out, SpeakRequest)]
    cup = next(i for i in last_ui(out).scene if i["label"] == "cup")
    assert cup["id"] == cup_id and cup["moved"] and cup["x"] < -0.4   # same cup, followed live (viewer x)


def test_describe_mentions_what_is_out_of_sight():
    b = Brain(CFG)
    for t in range(100, 104):
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.0, 1.5), obj("dining table", -0.3, 2.0),
                                               obj("cell phone", -0.32, 1.9)]))
    for t in range(104, 110):  # someone stands in front of the table: phone and table hidden
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.0, 1.5)]))
    text = spoken(b.handle(UiAction(ts=110, action="describe")))
    assert "I can see a cup" in text and "Out of sight, I remember" in text and "phone near the table" in text
    scene = last_ui(b.tick(110)).scene
    assert {i["label"]: i["visible"] for i in scene} == {"cup": True, "cell phone": False, "dining table": False}


def test_directions_follow_the_person_around_the_room():
    """The camera is on the station: the same cup is 'on your right' or 'on your left' depending on where you stand."""
    def describe_from(person_x):
        b = Brain(CFG)
        for t in range(100, 103):
            b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.0, 2.0), obj("person", person_x, 2.0)]))
        return spoken(b.handle(UiAction(ts=103, action="describe")))
    assert "cup on your right" in describe_from(0.6)    # you stand on the camera's right: the cup is to your right
    assert "cup on your left" in describe_from(-0.6)


def test_turning_the_head_changes_the_directions():
    """Camera on the station locates the person; the earphone says how far they turned since they last tapped the
    screen (to tap it you face it). Asking by voice does not need them to face the station."""
    from hub.messages import HeadOrientation, UserUtterance

    def ask(b, t, yaw):
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.6, 2.0), obj("person", 0.0, 2.0)]))
        b.handle(HeadOrientation(ts=t, yaw_deg=yaw))
        out = b.handle(UserUtterance(ts=t + 0.2, text="Jonathan, what's around me?"))
        b.handle(UserUtterance(ts=t + 0.4, text="thank you"))
        return spoken(out)

    b = Brain(CFG)
    for t in range(100, 103):
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.6, 2.0), obj("person", 0.0, 2.0)]))
    b.handle(HeadOrientation(ts=102.5, yaw_deg=0.0))
    b.handle(UiAction(ts=103, action="check_in"))            # a tap: they face the station now -> aligned
    assert "cup on your left" in ask(b, 104, 0.0)             # still facing the station
    assert "cup behind you" in ask(b, 106, -90.0)             # turned 90 degrees to the right
    assert "cup ahead of you" in ask(b, 108, 90.0)            # turned 90 degrees to the left


def test_without_an_aligned_earphone_they_are_assumed_to_face_the_station():
    from hub.messages import HeadOrientation

    b = Brain(CFG)
    for t in range(100, 103):
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.6, 2.0), obj("person", 0.0, 2.0)]))
    b.handle(HeadOrientation(ts=102.5, yaw_deg=-90.0))       # turned, but never aligned to the room
    assert "cup on your left" in spoken(b.handle(UiAction(ts=102.8, action="describe")))


def test_step_words_do_not_say_towards_me_once_the_person_turned():
    assert guide.steps_words(0.0, 1.9, facing_station=False) == "about three steps ahead"
    assert guide.steps_words(0.0, -1.3, facing_station=False) == "about two steps back"
    assert guide.nudge_words(0.1, 0.8, facing_station=False) == "A little further ahead"
    assert guide.nudge_words(0.1, 0.8) == "A little further towards me"


def test_guided_find_after_a_head_turn_says_ahead_not_towards_me():
    from hub.messages import HeadOrientation, PresenceEvent, UserUtterance
    b = Brain(CFG)
    for t in range(100, 103):
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.0, 1.0), obj("person", 0.0, 3.0)]))
        b.handle(PresenceEvent(ts=t, x=0.0, distance_m=3.0))
    b.handle(HeadOrientation(ts=102.5, yaw_deg=0.0))
    b.handle(UiAction(ts=103, action="check_in"))             # tap: facing the station, aligned
    b.handle(HeadOrientation(ts=104, yaw_deg=180.0))         # turned round: the cup (near the station) is behind
    b.handle(PresenceEvent(ts=104, x=0.0, distance_m=3.0))
    text = spoken(b.handle(UserUtterance(ts=104.2, text="Jonathan, where is my cup?")))
    # the cup lies between them and the station: "back" is right, "away from me" (old wording) was wrong
    assert "steps back" in text and "away from me" not in text and "towards me" not in text, text


def test_a_cup_missed_in_one_frame_is_still_in_view_when_described():
    b = Brain(CFG)
    for t in range(100, 104):
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.2, 1.5), obj("person", 0.0, 2.5)]))
    b.handle(SceneSnapshot(ts=104, objects=[obj("person", 0.0, 2.5)]))    # the cup is missed once
    text = spoken(b.handle(UiAction(ts=104.2, action="describe")))
    assert "I can see a cup" in text and "Out of sight" not in text, text


def test_a_stale_track_left_by_walking_away_is_not_you():
    b = Brain(CFG)
    for t in range(100, 103):
        b.handle(SceneSnapshot(ts=t, objects=[obj("person", 0.0, 1.0)]))
    b.handle(SceneSnapshot(ts=103, objects=[obj("person", 0.0, 2.0)]))   # walked 1 m away in a second: a new track
    me = b._me(103)
    assert me is not None and abs(me.distance_m - 2.0) < 0.01


def test_one_depth_spike_does_not_move_the_person():
    b = Brain(CFG)
    for i, d in enumerate([2.0, 2.0, 2.0, 5.5, 2.0]):           # stereo depth jumps once
        b.handle(PresenceEvent(ts=100 + i * 0.1, x=0.0, distance_m=d))
        assert abs(b._user_pos(100 + i * 0.1)[1] - 2.0) < 0.01


def test_you_are_on_the_map_from_the_camera_before_the_room_model_catches_up():
    b = Brain(CFG)
    b.handle(SceneSnapshot(ts=100, objects=[obj("cup", 0.2, 1.5)]))
    b.handle(SceneSnapshot(ts=101, objects=[obj("cup", 0.2, 1.5)]))
    b.handle(PresenceEvent(ts=101.5, x=0.5, distance_m=2.0))  # walked in between two snapshots
    you = b._map(101.6)[0]
    assert you["you"] and you["distance_m"] == 2.0 and you["x"] == -0.5   # mirrored for the viewer


def test_touching_the_face_aligns_the_heading_and_says_nothing():
    from hub.messages import HeadOrientation
    b = Brain(CFG)
    b.handle(PresenceEvent(ts=100, x=0.0, distance_m=2.0))
    b.handle(HeadOrientation(ts=100.2, yaw_deg=30.0))
    out = b.handle(UiAction(ts=100.5, action="touch"))
    assert b.heading_aligned(100.6) and not [o for o in out if isinstance(o, SpeakRequest)]


def test_map_items_are_metric_with_relations_and_widths():
    b = Brain(CFG)
    table = SeenObject(label="dining table", confidence=0.9, x=0.3, distance_m=1.9, box=(0.42, 0.48, 0.88, 0.92))
    cup = SeenObject(label="cup", confidence=0.9, x=0.22, distance_m=1.7, box=(0.58, 0.45, 0.64, 0.57))
    for t in range(100, 103):
        b.handle(SceneSnapshot(ts=t, objects=[table, cup]))
    scene = last_ui(b.handle(UiAction(ts=103, action="describe"))).scene
    by = {i["label"]: i for i in scene}
    lat = 0.3 * 1.9 * math.tan(math.radians(69.0) / 2)
    assert abs(by["dining table"]["lat_m"] + lat) < 0.02 and by["dining table"]["dep_m"] == 1.9  # mirrored
    assert 1.1 < by["dining table"]["w_m"] < 1.3                                                 # a real table
    assert by["cup"]["near"] == "dining table" and by["cup"]["on"] is True


def test_the_find_arrow_follows_the_person_between_spoken_hints():
    b = Brain(CFG)
    for t in range(100, 103):
        b.handle(SceneSnapshot(ts=t, objects=[obj("cup", 0.0, 1.0)]))
        b.handle(PresenceEvent(ts=t, x=-0.5, distance_m=2.5))
    first = last_ui(b.handle(UiAction(ts=103, action="find", target="cup"))).pointer
    for i in range(1, 8):                                    # walks across, between two 1 s ticks
        out = b.handle(PresenceEvent(ts=103 + i * 0.1, x=0.5, distance_m=2.5))
    assert b._pointer_ui["right_m"] != first["right_m"]
    assert not [o for o in out if isinstance(o, SpeakRequest)]  # no extra words, only the arrow moves


def test_describe_and_the_map_leave_out_what_the_camera_is_unsure_about():
    """T-39: a shadow called a skateboard (and a cup seen once at 55%) is neither said nor drawn."""
    b = with_baseline()
    for t in range(20, 26):
        b.handle(SceneSnapshot(ts=float(t), objects=[obj("chair", -0.3, 2.0, 0.8), obj("skateboard", 0.4, 1.5, 0.7),
                                                      obj("car", 0.0, 3.0, 0.95)]))
    b.handle(SceneSnapshot(ts=26.0, objects=[obj("chair", -0.3, 2.0, 0.8), obj("cup", 0.1, 1.0, 0.55)]))
    out = b.handle(UiAction(ts=26.5, action="describe"))
    said = spoken(out).lower()
    assert "chair" in said and "skateboard" not in said and "car" not in said and "cup" not in said
    labels = [i["label"] for i in last_ui(out).scene]
    assert "chair" in labels and not {"skateboard", "car", "cup"} & set(labels)
