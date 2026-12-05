import random

from hub.messages import SceneSnapshot, SeenObject
from hub.world import WorldModel


def o(label, x, d, conf=0.9):
    return SeenObject(label=label, confidence=conf, x=x, distance_m=d)


def feed(w, t0, t1, objs, jitter=0.0, seed=1):
    rnd, events = random.Random(seed), []
    for t in range(t0, t1 + 1):
        snap = [o(s.label, s.x + rnd.uniform(-jitter, jitter), s.distance_m + rnd.uniform(-jitter, jitter))
                if s.distance_m is not None else s for s in objs]
        events += w.update(SceneSnapshot(ts=float(t), objects=snap))
    return events


def test_stable_ids_under_jitter_and_no_false_moves():
    w = WorldModel()
    ev = feed(w, 0, 60, [o("cup", 0.2, 1.2), o("chair", -0.4, 2.5), o("tv", 0.1, 3.2)], jitter=0.03)
    assert sorted(t.label for t in w.things(60)) == ["chair", "cup", "tv"]
    assert len(w.tracks) == 3                                   # one track per thing, ids kept
    assert [e.kind for e in ev].count("appeared") == 3
    assert not [e for e in ev if e.kind == "moved"]


def test_one_frame_flicker_is_not_a_thing():
    w = WorldModel()
    feed(w, 0, 5, [o("cup", 0.2, 1.2)])
    w.update(SceneSnapshot(ts=6.0, objects=[o("cup", 0.2, 1.2), o("dog", 0.9, 2.0)]))
    feed(w, 7, 20, [o("cup", 0.2, 1.2)])
    assert [t.label for t in w.things(20)] == ["cup"]


def test_out_of_sight_is_remembered_not_shown_as_in_view():
    w = WorldModel()
    feed(w, 0, 5, [o("cup", 0.2, 1.2), o("cell phone", -0.5, 1.8)])
    feed(w, 6, 30, [o("cup", 0.2, 1.2)])                       # the phone is hidden now
    phone = w.best("cell phone")
    assert phone is not None and not w.visible(phone, 30) and w.visible(w.best("cup"), 30)
    items = {i["label"]: i for i in w.map_items(30)}
    assert items["cell phone"]["visible"] is False and items["cell phone"]["age_s"] == 25.0


def test_a_thing_slid_along_the_table_is_followed_and_reported_moved():
    w = WorldModel()
    feed(w, 0, 10, [o("cup", 0.0, 1.5)])
    cup_id = w.best("cup").id
    ev = feed(w, 11, 20, [o("cup", 0.5, 1.5)])                 # about 0.5 m to the side, and it stays there
    assert w.best("cup").id == cup_id                          # the same cup, not a new one
    assert [e.kind for e in ev] == ["moved"]
    assert abs(w.image_x(w.best("cup")) - 0.5) < 0.05


def test_carried_somewhere_else_is_the_same_thing_moved():
    w = WorldModel()
    feed(w, 0, 10, [o("remote", -0.6, 1.0)])
    rid = w.best("remote").id
    feed(w, 11, 20, [])                                        # picked up, out of sight
    ev = feed(w, 21, 24, [o("remote", 0.7, 2.8)])              # put down on the other side
    assert [t.id for t in w.tracks if t.label == "remote"] == [rid]
    assert [e.kind for e in ev] == ["moved"]
    assert any(i["moved"] for i in w.map_items(24))


def test_people_are_forgotten_quickly_and_not_found():
    w = WorldModel()
    feed(w, 0, 5, [o("person", 0.0, 1.5), o("cup", 0.2, 1.0)])
    feed(w, 6, 15, [o("cup", 0.2, 1.0)])
    assert w.best("person") is None and [t.label for t in w.things(15)] == ["cup"]


def test_near_furniture_and_map_items_in_viewer_coordinates():
    w = WorldModel()
    feed(w, 0, 5, [o("dining table", 0.3, 2.0), o("cell phone", 0.35, 1.9)])
    phone = w.best("cell phone")
    assert phone.near == "dining table"
    item = next(i for i in w.map_items(5) if i["label"] == "cell phone")
    assert item["x"] < 0 and item["visible"] and item["id"] == phone.id   # image right = viewer left


def test_without_depth_things_are_still_tracked_by_image_x():
    w = WorldModel()
    feed(w, 0, 5, [SeenObject("cup", 0.9, 0.3, None)])
    feed(w, 6, 8, [SeenObject("cup", 0.9, 0.32, None)])
    assert len(w.tracks) == 1 and w.best("cup").distance_m is None


def test_a_quick_jump_is_the_same_thing_not_a_second_one():
    w = WorldModel()
    feed(w, 0, 5, [o("cup", -0.5, 1.0), o("chair", 0.4, 2.5)])
    ev = feed(w, 6, 8, [o("cup", 0.6, 2.6), o("chair", 0.4, 2.5)])   # moved across the room between two frames
    assert len([t for t in w.tracks if t.label == "cup"]) == 1 and [e.kind for e in ev] == ["moved"]


def test_two_cups_side_by_side_stay_two_cups():
    w = WorldModel()
    ev = feed(w, 0, 10, [o("cup", -0.2, 1.0), o("cup", 0.3, 1.0)], jitter=0.02)
    assert len([t for t in w.tracks if t.label == "cup"]) == 2 and not [e for e in ev if e.kind == "moved"]


def test_one_false_detection_does_not_move_a_remembered_thing():
    w = WorldModel()
    feed(w, 0, 10, [o("cell phone", -0.5, 1.0)])
    pid = w.best("cell phone").id
    feed(w, 11, 20, [])                                          # phone out of sight
    ev = feed(w, 21, 21, [o("cell phone", 0.7, 2.8)])            # a single stray detection elsewhere
    ev += feed(w, 22, 30, [])
    phone = [t for t in w.tracks if t.id == pid][0]
    assert abs(phone.distance_m - 1.0) < 0.01 and not [e for e in ev if e.kind == "moved"]


def test_a_second_cup_while_the_first_is_missed_for_a_frame_is_a_second_cup():
    w = WorldModel()
    feed(w, 0, 10, [o("cup", -0.5, 1.0)])
    ev = feed(w, 11, 11, [o("cup", 0.6, 2.5)])                   # a second cup appears as the first is missed
    ev += feed(w, 12, 15, [o("cup", -0.5, 1.0), o("cup", 0.6, 2.5)])
    assert len([t for t in w.tracks if t.label == "cup"]) == 2 and not [e for e in ev if e.kind == "moved"]


def ob(label, x, d, box):
    return SeenObject(label=label, confidence=0.9, x=x, distance_m=d, box=box)


def test_a_cup_resting_on_the_table_is_on_it_and_one_in_front_is_only_near():
    w = WorldModel()
    table = ob("dining table", 0.3, 1.9, (0.42, 0.48, 0.88, 0.92))
    on = ob("cup", 0.22, 1.7, (0.58, 0.45, 0.64, 0.57))        # bottom edge on the table top, similar depth
    front = ob("cell phone", 0.3, 1.3, (0.62, 0.80, 0.68, 0.86))  # lower in the image: on the floor in front
    for t in range(0, 4):
        w.update(SceneSnapshot(ts=float(t), objects=[table, on, front]))
    cup, phone = w.best("cup"), w.best("cell phone")
    assert (cup.near, cup.on) == ("dining table", True)
    assert (phone.near, phone.on) == ("dining table", False)


def test_the_mock_room_puts_things_on_the_table_and_the_chair():
    from hub.mock import MockScene
    random.seed(3)
    scene, w = MockScene(bus=None, miss_rate=0.0), WorldModel()
    for t in range(0, 4):
        w.update(scene.snapshot(now=float(t)))
    assert w.best("cup").on and w.best("cup").near == "dining table"
    assert w.best("remote").on and w.best("remote").near == "chair"


def test_the_room_is_remembered_across_a_restart(tmp_path):
    w = WorldModel()
    feed(w, 0, 5, [o("cup", 0.2, 1.2), o("person", 0.0, 2.0)])
    w.save(tmp_path / "world.json")
    w2 = WorldModel()
    assert w2.load(tmp_path / "world.json") == 1                # the cup, not the person
    cup = w2.best("cup")
    assert cup.pos() == w.best("cup").pos() and not w2.visible(cup, 3600.0)
    feed(w2, 3600, 3602, [o("cup", 0.2, 1.2)])                   # seen again: the same thing, not a second cup
    assert len([t for t in w2.tracks if t.label == "cup"]) == 1
    assert WorldModel().load(tmp_path / "missing.json") == 0


# ---- T-39: confidence thresholds (a shadow is not a skateboard) ----
def run(w, t0, t1, label, conf, x=0.2, d=1.2):
    for t in range(t0, t1 + 1):
        w.update(SceneSnapshot(ts=float(t), objects=[o(label, x, d, conf)]))


def test_one_unsure_look_is_not_shown_but_a_sure_one_is():
    w = WorldModel()
    w.update(SceneSnapshot(ts=1.0, objects=[o("cup", 0.2, 1.2, 0.6)]))
    assert w.things(1.0) == []                                  # in view for one frame at 60%: wait for a second look
    w2 = WorldModel()
    w2.update(SceneSnapshot(ts=1.0, objects=[o("cup", 0.2, 1.2, 0.85)]))
    assert [t.label for t in w2.things(1.0)] == ["cup"]         # 85% counts at once


def test_a_thing_the_camera_is_never_sure_about_stays_off_the_map():
    w = WorldModel()
    run(w, 0, 30, "bottle", 0.52)                               # seen 31 times, always at 52%
    assert w.things(30.0) == [] and w.tracks and w.tracks[0].hits == 31
    w2 = WorldModel()
    run(w2, 0, 5, "bottle", 0.7)
    assert [t.label for t in w2.things(5.0)] == ["bottle"]


def test_unlikely_kinds_need_more_and_outdoor_kinds_never_count():
    w = WorldModel()
    run(w, 0, 10, "skateboard", 0.7)                            # a shadow under the table
    run(w, 0, 10, "car", 0.99)
    assert w.tracks == [] and w.dropped["skateboard"] == 11 and w.dropped["car"] == 11
    run(w, 11, 15, "skateboard", 0.9)                           # a real skateboard, clearly seen
    assert [t.label for t in w.things(15.0)] == ["skateboard"]


def test_out_of_sight_it_is_kept_only_if_it_was_sure_or_seen_often():
    w = WorldModel()
    run(w, 0, 2, "cup", 0.8)                                    # sure
    run(w, 0, 2, "cell phone", 0.65, x=-0.5, d=1.8)             # fairly sure, seen three times
    run(w, 0, 8, "remote", 0.65, x=0.5, d=2.0)                  # fairly sure, seen nine times
    w.update(SceneSnapshot(ts=20.0, objects=[]))                # all out of sight now
    assert sorted(t.label for t in w.things(20.0)) == ["cup", "remote"]


def test_the_mean_confidence_decides_not_the_best_look():
    w = WorldModel()
    for t, conf in enumerate([0.9, 0.5, 0.5, 0.5, 0.5, 0.5]):
        w.update(SceneSnapshot(ts=float(t), objects=[o("cup", 0.2, 1.2, conf)]))
    assert w.tracks[0].conf < 0.6 and w.things(5.0) == []


def test_furniture_needs_less():
    w = WorldModel()
    run(w, 0, 3, "chair", 0.55)
    assert [t.label for t in w.things(3.0)] == ["chair"]


def test_memory_from_an_older_file_is_hidden_until_it_is_seen_again():
    import json

    w = WorldModel()
    old = [{"id": 1, "label": "skateboard", "x": 0.1, "distance_m": 2.0, "lat": 0.2, "first_ts": 0.0, "ts": 5.0,
            "hits": 4, "near": "dining table", "on": False, "box": None}]      # no confidence in it: written by an older version
    assert w.load_json(json.dumps(old)) == 1
    assert w.things(100.0) == []                                # not drawn, not described
    run(w, 200, 203, "skateboard", 0.9, x=0.1, d=2.0)          # really seen again
    assert [t.label for t in w.things(203.0)] == ["skateboard"]


def test_confidence_survives_a_save_and_load():
    w = WorldModel()
    run(w, 0, 3, "cup", 0.8)
    w2 = WorldModel()
    w2.load_json(w.to_json())
    t = w2.tracks[0]
    assert abs(t.conf - 0.8) < 1e-9 and t.conf_n == 4


def test_settings_from_the_environment(monkeypatch):
    from hub.world import WorldConfig

    monkeypatch.setenv("WORLD_SHOW_CONF", "0.7")
    monkeypatch.setenv("WORLD_CLASS_CONF", "skateboard=0.95, cup=0.4, nonsense, bad=x")
    monkeypatch.setenv("WORLD_IGNORE", "car, truck")
    monkeypatch.setenv("WORLD_MEMORY_HITS", "many")             # not a number: the default stays
    c = WorldConfig.from_env(min_conf=0.5)
    assert c.show_conf == 0.7 and c.memory_hits == 6
    assert c.class_conf["skateboard"] == 0.95 and c.class_conf["cup"] == 0.4 and "bad" not in c.class_conf
    assert c.ignore == ("car", "truck")
    monkeypatch.setenv("WORLD_IGNORE", "none")
    assert WorldConfig.from_env().ignore == ()
