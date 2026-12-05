from earable.messages import EarableFeatures
from hub.brain import Brain, BrainConfig
from hub.messages import CallRequest, FallEvent, SpeakRequest, StressEvent, UiAction, UiState

CFG = BrainConfig(baseline_s=10, baseline_min_samples=5, stress_hold_s=5, stress_intro_s=3,
                  recover_hold_s=3, cooldown_s=30, fall_countdown_s=20, fall_countdown_both_s=10)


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
