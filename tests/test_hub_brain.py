from earable.messages import EarableFeatures
from hub.brain import Brain, BrainConfig
from hub.messages import CallRequest, FallEvent, PresenceEvent, SpeakRequest, StressEvent, UiAction, UiState

CFG = BrainConfig(baseline_s=10, baseline_min_samples=5, stress_hold_s=5, stress_intro_s=3,
                  recover_hold_s=3, cooldown_s=30, fall_countdown_s=20, fall_countdown_both_s=10,
                  relax_s=20, greet_after_s=60)


def feats(t, hr, quality=0.95, motion=0.03):
    return EarableFeatures(ts=t, hr_bpm=hr, quality=quality, motion_level=motion)


def kinds(out, cls):
    return [m for m in out if isinstance(m, cls)]


def last_ui(out):
    return kinds(out, UiState)[-1]


def run(brain, t0, t1, hr, **kw):
    """Feed one reading per second from t0 to t1 (inclusive), tick after each, return all outputs."""
    out = []
    for t in range(int(t0), int(t1) + 1):
        out += brain.handle(feats(t, hr, **kw))
        out += brain.tick(t)
    return out


def with_baseline():
    b = Brain(CFG)
    run(b, 0, 12, 70)
    assert b.baseline == 70
    return b


def test_baseline_is_learned_before_any_reaction():
    b = Brain(CFG)
    out = run(b, 0, 8, 100)  # high from the start, but there is no baseline yet
    assert b.baseline is None and not kinds(out, StressEvent)


def test_stress_flow_ends_calm():
    b = with_baseline()
    out = run(b, 13, 20, 95)  # 36% over baseline for more than 5 s
    stress = kinds(out, StressEvent)
    assert len(stress) == 1 and stress[0].level == "medium" and 0 < stress[0].score < 1
    assert b.mode in ("stress", "breathing")
    out = run(b, 21, 25, 95)
    assert b.mode == "breathing"
    out = run(b, 26, 32, 72)  # back near baseline for the recover time
    assert b.mode == "ok"
    assert any("calmer" in s.text for s in kinds(out, SpeakRequest))


def test_no_second_alert_during_cooldown():
    b = with_baseline()
    run(b, 13, 32, 95)
    run(b, 33, 40, 72)
    assert b.mode == "ok"
    out = run(b, 41, 50, 95)  # high again right away
    assert not kinds(out, StressEvent)


def test_bad_signal_and_motion_are_ignored():
    b = with_baseline()
    assert not kinds(run(b, 13, 30, 110, quality=0.1), StressEvent)
    assert not kinds(run(b, 31, 50, 110, motion=0.9), StressEvent)
    assert b.mode == "ok"


def test_stale_heart_rate_is_hidden():
    b = with_baseline()
    assert last_ui(b.tick(12)).hr_bpm == 70
    assert last_ui(b.tick(60)).hr_bpm is None


def test_fall_counts_down_then_calls():
    b = with_baseline()
    out = b.handle(FallEvent(ts=100, confidence=0.9, source="camera"))
    assert last_ui(out).mode == "fall_alert" and last_ui(out).countdown_s == 20
    assert kinds(out, SpeakRequest)[0].interrupt
    assert last_ui(b.tick(110)).countdown_s == 10
    out = b.tick(120)
    assert last_ui(out).mode == "calling"
    assert kinds(out, CallRequest)[0].reason == "no answer after a fall"


def test_two_sources_shorten_the_wait():
    b = with_baseline()
    b.handle(FallEvent(ts=100, confidence=0.9, source="camera"))
    out = b.handle(FallEvent(ts=103, confidence=0.8, source="imu"))
    assert last_ui(out).countdown_s == 10  # deadline moved from 120 to 103 + 10
    assert last_ui(b.tick(112)).mode == "fall_alert"
    assert last_ui(b.tick(113)).mode == "calling"


def test_im_ok_cancels_and_blocks_the_same_fall():
    b = with_baseline()
    b.handle(FallEvent(ts=100, confidence=0.9, source="camera"))
    out = b.handle(UiAction(ts=105, action="im_ok"))
    assert last_ui(out).mode == "ok"
    assert not b.handle(FallEvent(ts=106, confidence=0.9, source="imu"))  # still the same fall
    assert b.handle(FallEvent(ts=130, confidence=0.9, source="imu"))  # a new one


def test_no_stress_alert_right_after_a_fall_is_cleared():
    b = with_baseline()
    b.handle(FallEvent(ts=100, confidence=0.9, source="camera"))
    b.handle(UiAction(ts=110, action="im_ok"))
    out = run(b, 111, 125, 90)  # pulse still raised after the fall
    assert not kinds(out, StressEvent) and b.mode == "ok"


def test_low_confidence_fall_is_ignored():
    assert not with_baseline().handle(FallEvent(ts=100, confidence=0.3, source="camera"))


def test_call_button_and_cancel():
    b = with_baseline()
    out = b.handle(UiAction(ts=100, action="call"))
    assert last_ui(out).mode == "calling" and kinds(out, CallRequest)[0].reason == "call button"
    assert last_ui(b.handle(UiAction(ts=102, action="im_ok"))).mode == "ok"


# ---- companion (T-26) ----

def test_expression_follows_the_mode():
    b = with_baseline()
    assert last_ui(b.tick(13)).expression == "neutral"
    assert last_ui(b.handle(FallEvent(ts=100, confidence=0.9, source="camera"))).expression == "concerned"
    out = b.handle(UiAction(ts=102, action="im_ok"))
    assert last_ui(out).expression == "happy"  # relieved, for a few seconds
    assert last_ui(b.tick(102 + CFG.expression_s)).expression == "neutral"


def test_greets_on_arrival_and_eyes_follow():
    b = with_baseline()
    out = b.handle(PresenceEvent(ts=100, x=0.5))
    assert "lovely to see you" in kinds(out, SpeakRequest)[0].text
    assert last_ui(out).expression == "happy" and last_ui(out).gaze_x == -0.5  # mirrored for the screen
    out = b.handle(PresenceEvent(ts=101, x=-0.2))
    assert not kinds(out, SpeakRequest) and last_ui(out).gaze_x == 0.2  # still here: no second hello
    assert last_ui(b.tick(110)).gaze_x is None  # gone from view: the eyes wander
    assert not kinds(b.handle(PresenceEvent(ts=130, x=0)), SpeakRequest)  # short absence
    assert kinds(b.handle(PresenceEvent(ts=200, x=0)), SpeakRequest)  # back after a while


def test_check_in_reports_the_heart_rate():
    b = with_baseline()
    out = b.handle(UiAction(ts=12, action="check_in"))
    assert "steady, at 70 beats" in kinds(out, SpeakRequest)[0].text and b.mode == "ok"
    out = b.handle(UiAction(ts=60, action="check_in"))  # heart rate is stale by now
    assert "earphone" in kinds(out, SpeakRequest)[0].text


def test_relax_runs_its_time_even_when_calm():
    b = with_baseline()
    out = b.handle(UiAction(ts=13, action="relax"))
    assert last_ui(out).mode == "breathing" and not kinds(out, StressEvent)
    run(b, 14, 30, 70)  # already calm, but the session the person asked for keeps going
    assert b.mode == "breathing"
    out = run(b, 31, 34, 70)
    assert b.mode == "ok" and any("lighter" in s.text for s in kinds(out, SpeakRequest))


def test_im_ok_ends_relax_and_companion_buttons_wait_during_alerts():
    b = with_baseline()
    b.handle(UiAction(ts=13, action="relax"))
    assert last_ui(b.handle(UiAction(ts=15, action="im_ok"))).mode == "ok"
    b.handle(FallEvent(ts=100, confidence=0.9, source="camera"))
    assert not b.handle(UiAction(ts=101, action="relax"))
    assert not b.handle(UiAction(ts=101, action="check_in"))
    assert b.mode == "fall_alert"


def test_describe_answers_honestly_until_vision_exists():
    out = with_baseline().handle(UiAction(ts=13, action="describe"))
    assert "aren't ready" in kinds(out, SpeakRequest)[0].text


def test_quick_heart_check_in_asks_to_breathe_and_yes_starts_it():
    from hub.messages import UserUtterance

    b = with_baseline()
    run(b, 13, 15, 88)                                         # quick, but not long enough for a stress alert
    out = b.handle(UiAction(ts=15.5, action="check_in"))
    said = kinds(out, SpeakRequest)[0].text
    assert "a little quick" in said and "Shall we breathe" in said
    out = b.handle(UserUtterance(ts=18, text="okay"))         # no wake word: it is a reply
    assert last_ui(out).mode == "breathing"
    b2 = with_baseline()
    b2.handle(UiAction(ts=15, action="check_in"))              # steady: nothing is asked
    assert b2.handle(UserUtterance(ts=17, text="yes")) == []


def test_fall_prompts_get_more_urgent_before_the_call():
    from hub.brain import FALL_LAST_PROMPT, FALL_PROMPT

    b = with_baseline()
    b.handle(FallEvent(ts=100, confidence=0.9, source="camera"))  # 20 s countdown, a prompt every 7 s
    assert [m.text for m in kinds(b.tick(107), SpeakRequest)] == [FALL_PROMPT]
    assert [m.text for m in kinds(b.tick(114), SpeakRequest)] == [FALL_LAST_PROMPT]
    assert kinds(b.tick(120), CallRequest)


def test_frequent_sentences_vary_and_greetings_use_the_name():
    from dataclasses import replace

    from hub.messages import UserUtterance

    b = Brain(replace(CFG, person_name="Anna"))
    a = kinds(b.handle(UserUtterance(ts=100, text="Jonathan, thank you")), SpeakRequest)[0].text
    c = kinds(b.handle(UserUtterance(ts=101, text="Jonathan, thank you")), SpeakRequest)[0].text
    assert a != c
    assert ", Anna! It's lovely to see you." in kinds(b.handle(PresenceEvent(ts=200, x=0.0)), SpeakRequest)[0].text


def test_check_in_mentions_the_breathing_when_the_earphone_measured_it():
    b = with_baseline()
    b.handle(EarableFeatures(ts=14, hr_bpm=70, quality=0.95, motion_level=0.03, resp_rate_bpm=14))
    said = kinds(b.handle(UiAction(ts=15, action="check_in")), SpeakRequest)[0].text
    assert "nice and steady" in said and "your breathing is calm" in said
    b.handle(EarableFeatures(ts=20, hr_bpm=70, quality=0.95, motion_level=0.03, resp_rate_bpm=26))
    said = kinds(b.handle(UiAction(ts=21, action="check_in")), SpeakRequest)[0].text
    assert "breathing is a little fast" in said and "Shall we breathe together?" in said
    b.handle(feats(199, 70))                                 # a fresh heart rate, but no breathing rate since 20
    said = kinds(b.handle(UiAction(ts=200, action="check_in")), SpeakRequest)[0].text
    assert "nice and steady" in said and "breathing" not in said   # an old breathing rate is not mentioned


def test_earphone_button_is_a_hands_free_im_okay_but_never_cancels_a_call():
    from hub.messages import EarableButton, UserUtterance

    b = with_baseline()
    b.handle(FallEvent(ts=100, confidence=0.9, source="camera"))
    assert last_ui(b.handle(EarableButton(ts=103))).mode == "ok"          # "I'm okay" during a fall alert
    b.handle(UiAction(ts=200, action="call"))
    assert b.handle(EarableButton(ts=202)) == [] and b.mode == "calling"  # an accidental press keeps the call
    b.handle(UiAction(ts=210, action="im_ok"))
    out = b.handle(EarableButton(ts=300))                                  # nothing going on: it listens
    assert "listening" in kinds(out, SpeakRequest)[0].text or "What can I do" in kinds(out, SpeakRequest)[0].text
    assert "heart" in kinds(b.handle(UserUtterance(ts=305, text="how am I")), SpeakRequest)[0].text  # no wake word


def test_a_reminder_cut_off_by_a_fall_comes_back_later():
    from hub.messages import UserUtterance
    from hub.reminders import Reminder, ReminderSchedule

    rs = ReminderSchedule([Reminder("Time for your tablets.")])
    b = Brain(CFG, rs)
    rs.trigger_next()
    out = b.tick(100)
    assert any("tablets" in s.text for s in kinds(out, SpeakRequest))
    b.handle(FallEvent(ts=101, confidence=0.9, source="camera"))
    b.handle(UiAction(ts=103, action="im_ok"))
    assert not any("tablets" in s.text for t in range(104, 110) for s in kinds(b.tick(t), SpeakRequest))
    out = b.tick(103 + b.cfg.reminder_snooze_s + 1)
    assert any("tablets" in s.text for s in kinds(out, SpeakRequest))
    # one that was answered is not repeated
    rs.trigger_next()
    b.tick(1000)
    b.handle(UserUtterance(ts=1001, text="yes"))
    b.handle(FallEvent(ts=1002, confidence=0.9, source="camera"))
    b.handle(UiAction(ts=1003, action="im_ok"))
    assert not any("tablets" in s.text for t in range(1004, 1004 + 700, 50) for s in kinds(b.tick(t), SpeakRequest))


def test_stop_on_the_stress_screen_ends_it_instead_of_starting_the_exercise():
    from hub.messages import UserUtterance

    b = with_baseline()
    t = 13
    while b.mode != "stress":  # the first second of the stress screen, before the exercise starts
        run(b, t, t, 95)
        t += 1
    b.handle(UserUtterance(ts=t, text="stop"))
    t += 1
    assert b.mode == "ok"
    out = run(b, t, t + 18, 95)  # the pulse is still up, but the cooldown holds
    assert b.mode == "ok" and not kinds(out, StressEvent)
