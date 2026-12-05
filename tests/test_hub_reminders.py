"""Reminders: the schedule (simulated clock) and how the brain speaks them."""
import json
import time

from hub.brain import Brain, BrainConfig
from hub.messages import SpeakRequest, UiAction, UiState
from hub.reminders import Reminder, ReminderSchedule, clock_words, parse

CFG = BrainConfig(reminder_s=20)


def at(h, m=0, s=0, day=10):
    return time.mktime((2026, 12, day, h, m, s, 0, 0, -1))


def kinds(out, cls):
    return [m for m in out if isinstance(m, cls)]


def test_parse_and_words():
    assert parse({"time": "09:00", "text": "x"}).clock == (9, 0)
    assert parse({"time": "every 2h", "text": "x"}).every_s == 7200
    assert parse({"time": "every 30 min", "text": "x"}).every_s == 1800
    for bad in ("25:00", "soon", "every 0h"):
        try:
            parse({"time": bad, "text": "x"})
        except ValueError:
            continue
        raise AssertionError(bad)
    assert [clock_words(*c) for c in ((9, 0), (14, 30), (0, 0), (17, 5))] == [
        "nine o'clock", "half past two", "twelve o'clock", "five oh five"]
    assert Reminder("Time for your tablets.", clock=(9, 0)).spoken() == "It's nine o'clock. Time for your tablets."
    assert Reminder("Water?", every_s=60).spoken() == "Water?"
    assert Reminder("Tablets.", clock=(9, 0)).spoken(at(14, 30)) == "It's half past two. Tablets."


def test_clock_reminder_fires_once_per_day():
    s = ReminderSchedule([parse({"time": "09:00", "text": "tablets"})])
    assert s.due(at(8, 59, 0)) == []
    assert s.due(at(8, 59, 30)) == []
    assert [r.text for r in s.due(at(9, 0, 1))] == ["tablets"]
    assert s.due(at(9, 0, 2)) == [] and s.due(at(9, 30)) == []
    assert [r.text for r in s.due(at(9, 0, 1, day=11))] == ["tablets"]  # next day, after a long gap


def test_started_after_the_time_does_not_fire_and_midnight_straddle_works():
    s = ReminderSchedule([parse({"time": "09:00", "text": "tablets"})])
    assert s.due(at(10)) == [] and s.due(at(10, 1)) == []
    s = ReminderSchedule([parse({"time": "00:00", "text": "late"})])
    s.due(at(23, 59, 59))
    assert len(s.due(at(0, 0, 1, day=11))) == 1


def test_interval_reminder_skips_missed_occurrences():
    s = ReminderSchedule([parse({"time": "every 2h", "text": "water"})])
    assert s.due(at(8)) == [] and s.due(at(9, 59)) == []
    assert len(s.due(at(10))) == 1 and s.due(at(10, 1)) == []
    assert len(s.due(at(15))) == 1 and s.due(at(15, 1)) == []  # slept through three: one reminder, not three
    assert len(s.due(at(16))) == 1


def test_trigger_next_rotates_and_from_file(tmp_path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps([{"time": "09:00", "text": "a"}, {"time": "bogus", "text": "b"},
                             {"time": "every 1h", "text": "c"}]))
    s = ReminderSchedule.from_file(str(p))
    assert [r.text for r in s.reminders] == ["a", "c"]  # the bad one is skipped
    s.trigger_next()
    s.trigger_next()
    s.trigger_next()
    assert [r.text for r in s.due(at(8))] == ["a", "c", "a"]
    assert ReminderSchedule.from_file(str(tmp_path / "missing.json")).reminders == []
    assert ReminderSchedule([]).trigger_next() is None
    assert len(ReminderSchedule.from_file("config/reminders.json").reminders) == 3  # the shipped examples


def brain_with(*items):
    sched = ReminderSchedule([parse(i) for i in items])
    return Brain(CFG, sched), sched


def test_brain_speaks_a_due_reminder_warmly_and_it_expires():
    b, s = brain_with({"time": "09:00", "text": "Time for your morning tablets."})
    b.tick(at(8, 59))
    out = b.tick(at(9, 0, 1))
    assert [m.text for m in kinds(out, SpeakRequest)] == ["It's nine o'clock. Time for your morning tablets."]
    ui = kinds(out, UiState)[-1]
    assert ui.mode == "ok" and ui.expression == "happy" and ui.message == "Time for your morning tablets."
    assert b.tick(at(9, 0, 15))[-1].message == "Time for your morning tablets."  # still up
    assert b.tick(at(9, 0, 22))[-1].message == "I'm right here with you"          # 20 s over
    assert kinds(b.tick(at(9, 5)), SpeakRequest) == []                               # and not again


def test_brain_holds_a_reminder_until_ok_and_dismisses_it():
    b, s = brain_with({"time": "every 1h", "text": "How about a glass of water?"})
    t = at(8)
    b.tick(t)
    b.handle(UiAction(ts=t + 3590, action="call"))      # calling help
    assert b.mode == "calling"
    out = b.tick(t + 3600)
    assert kinds(out, SpeakRequest) == [] and b.mode == "calling"  # held
    b.handle(UiAction(ts=t + 3610, action="im_ok"))
    out = b.tick(t + 3611)
    assert [m.text for m in kinds(out, SpeakRequest)] == ["How about a glass of water?"]
    out = b.handle(UiAction(ts=t + 3613, action="im_ok"))  # "I'm okay" dismisses it
    assert kinds(out, UiState)[-1].message == "I'm right here with you"
    assert b.mode == "ok"
    # the check-in button dismisses too (and still checks in)
    s.trigger_next()
    b.tick(t + 3700)
    out = b.handle(UiAction(ts=t + 3702, action="check_in"))
    assert kinds(out, UiState)[-1].message == "I'm right here with you" and kinds(out, SpeakRequest)


def test_two_due_together_come_one_after_the_other():
    b, s = brain_with({"time": "every 1h", "text": "first"}, {"time": "every 1h", "text": "second"})
    b.tick(at(8))
    said = [m.text for m in kinds(b.tick(at(9)), SpeakRequest)]
    assert said == ["first"]
    said = [m.text for m in kinds(b.tick(at(9, 0, 21)), SpeakRequest)]
    assert said == ["second"]


def test_reminder_waits_until_someone_is_around():
    from hub.brain import Brain, BrainConfig
    from hub.messages import PresenceEvent, SpeakRequest
    from hub.reminders import Reminder, ReminderSchedule

    sched = ReminderSchedule([Reminder("Time for a glass of water.", every_s=60)])
    b = Brain(BrainConfig(), sched)
    b.tick(0)                                  # the interval starts counting here
    b.handle(PresenceEvent(ts=1, x=0.0))       # the camera saw someone once
    out = b.tick(1000)                         # due, but nobody seen for 999 s
    assert not [m for m in out if isinstance(m, SpeakRequest)]
    b.handle(PresenceEvent(ts=1001, x=0.0))    # back (the greeting is spoken here)
    out = b.tick(1002)
    assert any("water" in m.text for m in out if isinstance(m, SpeakRequest))


def test_not_yet_to_a_reminder_brings_it_back_later_and_done_thanks():
    from hub.messages import UserUtterance

    b, s = brain_with({"time": "09:00", "text": "Time for your morning tablets."})
    b.tick(at(8, 59))
    b.tick(at(9, 0, 1))                                            # spoken; the station waits for an answer
    out = b.handle(UserUtterance(ts=at(9, 0, 5), text="not yet"))
    assert [m.text for m in kinds(out, SpeakRequest)] == ["Alright, I'll remind you again a little later."]
    assert kinds(b.tick(at(9, 5)), SpeakRequest) == []              # not before the snooze is over
    out = b.tick(at(9, 10, 6))                                      # 10 min after "not yet"
    assert [m.text for m in kinds(out, SpeakRequest)] == ["Time for your morning tablets."]  # prebaked as is
    out = b.handle(UserUtterance(ts=at(9, 10, 9), text="done"))
    assert [m.text for m in kinds(out, SpeakRequest)] == ["Lovely, thank you."]
    assert kinds(b.tick(at(9, 30)), SpeakRequest) == []             # answered: gone for today
