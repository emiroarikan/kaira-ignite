from hub.brain import Brain, BrainConfig
from hub.messages import CallRequest, SceneSnapshot, SeenObject, SpeakRequest, UiState, UserUtterance

CFG = BrainConfig(fall_countdown_s=20, listen_window_s=12)


def say(b, t, text):
    return b.handle(UserUtterance(ts=t, text=text))


def spoken(out):
    return " ".join(m.text for m in out if isinstance(m, SpeakRequest))


def mode(out):
    return [m for m in out if isinstance(m, UiState)][-1].mode


def test_room_talk_without_the_wake_word_is_ignored():
    b = Brain(CFG)
    assert say(b, 100, "where is my phone, I told him") == []
    assert say(b, 101, "so what do you see in this") == []


def test_wake_word_then_find_and_describe():
    b = Brain(CFG)
    for t in range(90, 93):
        b.handle(SceneSnapshot(ts=t, objects=[SeenObject("cell phone", 0.9, 0.4, 1.5)]))
    out = say(b, 93, "Jonathan, where is my phone?")
    assert mode(out) == "find" and "Your phone is" in spoken(out)
    out = say(b, 95, "Jonathan, what's around me")          # a new question replaces the open answer
    assert mode(out) == "describe" and "I can see a phone" in spoken(out)
    out = say(b, 97, "thank you")                         # a reply right after it spoke: no wake word needed
    assert mode(out) == "ok"


def test_wake_word_alone_opens_a_conversation():
    b = Brain(CFG)
    assert "I'm listening" in spoken(say(b, 100, "Jonathan"))
    assert "heart" in spoken(say(b, 105, "how am I"))     # within the window
    assert say(b, 140, "how am I") == []                  # window closed


def test_help_starts_the_fall_flow_and_yes_calls():
    b = Brain(CFG)
    out = say(b, 100, "Help!")                             # emergencies need no wake word
    assert mode(out) == "fall_alert" and "Shall I call for help" in spoken(out)
    out = say(b, 103, "yes")
    assert mode(out) == "calling" and [m for m in out if isinstance(m, CallRequest)]


def test_help_then_im_okay_cancels():
    b = Brain(CFG)
    say(b, 100, "I fell")
    out = say(b, 104, "I'm okay")
    assert mode(out) == "ok"


def test_help_with_no_answer_calls_after_the_countdown():
    b = Brain(CFG)
    say(b, 100, "I can't get up")
    out = b.tick(121)
    assert [m for m in out if isinstance(m, CallRequest)]


def test_unknown_request_gets_a_gentle_hint():
    b = Brain(CFG)
    assert "didn't catch that" in spoken(say(b, 100, "Jonathan, what is the capital of France"))


def test_look_again_and_find_something_else_buttons_work_on_an_open_answer():
    from hub.messages import UiAction
    b = Brain(CFG)
    for t in range(90, 93):
        b.handle(SceneSnapshot(ts=t, objects=[SeenObject("cell phone", 0.9, 0.4, 1.5),
                                              SeenObject("cup", 0.9, -0.3, 1.0)]))
    out = b.handle(UiAction(ts=93, action="describe"))
    assert mode(out) == "describe"
    out = b.handle(UiAction(ts=95, action="describe"))                      # "Look again"
    assert mode(out) == "describe" and "I can see" in spoken(out)
    out = b.handle(UiAction(ts=97, action="find", target="cell phone"))     # Find my... from the map screen
    assert mode(out) == "find" and "phone" in spoken(out)
    out = b.handle(UiAction(ts=99, action="find", target="cup"))            # "Find something else"
    assert mode(out) == "find" and "cup" in spoken(out)


def stopped(out):
    return [m for m in out if isinstance(m, SpeakRequest) and m.text == "" and m.interrupt]


def test_stop_cuts_the_answer_off_and_closes_the_find_screen():
    b = Brain(CFG)
    for t in range(90, 93):
        b.handle(SceneSnapshot(ts=t, objects=[SeenObject("cell phone", 0.9, 0.4, 1.5)]))
    assert mode(say(b, 93, "Jonathan, where is my phone?")) == "find"
    out = say(b, 94, "stop")                               # no wake word: it is said while the station talks
    assert stopped(out) and spoken(out).strip() == "" and mode(out) == "ok"
    assert say(b, 96, "how am I") == []                    # the conversation is over: wake word again


def test_stop_ends_breathing_quietly():
    b = Brain(CFG)
    assert mode(say(b, 100, "Jonathan, let's breathe")) == "breathing"
    out = say(b, 105, "be quiet")
    assert stopped(out) and mode(out) == "ok"


def test_stop_during_a_fall_alert_still_means_im_okay():
    b = Brain(CFG)
    say(b, 100, "Help!")
    out = say(b, 103, "stop")
    assert mode(out) == "ok" and not stopped(out)


def test_reply_window_starts_when_the_speech_ends():
    b = Brain(CFG)
    say(b, 100, "Jonathan")                                   # "Yes? I'm listening." asked at 100, window 12 s
    b.speech_finished(110)                                 # ... but it only finished playing at 110
    assert "heart" in spoken(say(b, 120, "how am I"))     # 10 s after the end: still a reply
    say(b, 130, "stop")
    b.speech_finished(131)                                 # a cut-off sentence must not reopen the window
    assert say(b, 135, "how am I") == []


def _alert(b, via):
    """A fall alert (via="alert") or the call that follows it (via="calling")."""
    say(b, 100, "Help!")
    if via == "calling":
        b.tick(100 + CFG.fall_countdown_s + 1)
        assert b.mode == "calling"
    assert b.mode in ("fall_alert", "calling")


def test_a_plain_no_or_no_help_me_does_not_cancel_an_alert():
    for via in ("alert", "calling"):
        for text in ("no", "No.", "nope", "no I'm not", "No, help me!", "no please help"):
            b = Brain(CFG)
            _alert(b, via)
            m = b.mode
            say(b, 150, text)
            assert b.mode == m, (via, text)


def test_an_explicit_okay_still_cancels_an_alert():
    for via in ("alert", "calling"):
        for text in ("I'm okay", "no I'm fine", "No, I'm okay", "never mind", "I don't need help", "no help needed"):
            b = Brain(CFG)
            _alert(b, via)
            say(b, 150, text)
            assert b.mode == "ok", (via, text)


def test_not_yet_still_snoozes_a_reminder():
    from hub.reminders import Reminder, ReminderSchedule

    rs = ReminderSchedule([Reminder("Time for your tablets.")])
    b = Brain(CFG, rs)
    rs.trigger_next()
    b.tick(100)
    out = say(b, 103, "not yet")
    assert "remind you again" in spoken(out) and b.mode == "ok"


def test_sentences_that_ask_nothing_do_not_open_the_reply_window():
    """Room talk after a greeting, "you're welcome" or "sorry" must not be taken for an answer (it got a reply of
    its own, which opened the window again: the station answered the whole room)."""
    from hub.brain import Brain, BrainConfig
    from hub.messages import PresenceEvent, SpeakRequest, UserUtterance

    b = Brain(BrainConfig.demo())
    said = [m for m in b.handle(PresenceEvent(ts=100, x=0.0)) if isinstance(m, SpeakRequest)]
    assert said and "lovely to see you" in said[0].text
    assert b.expecting_reply(101) is False
    assert b.handle(UserUtterance(ts=102, text="I'm pretty hungry")) == []          # room talk after the greeting
    b.handle(UserUtterance(ts=110, text="Jonathan, thanks"))
    assert b.expecting_reply(111) is False                                          # "you're welcome" asks nothing
    b.handle(UserUtterance(ts=120, text="Jonathan, blah blah"))                         # "Sorry, I didn't catch that"
    assert b.expecting_reply(121) is False
    assert b.handle(UserUtterance(ts=122, text="so anyway")) == []
    b.handle(UserUtterance(ts=130, text="Jonathan"))                                    # "Yes? I'm listening." does ask
    assert b.expecting_reply(131) is True


def test_a_mis_heard_how_am_i_is_not_an_emergency():
    from hub.brain import Brain, BrainConfig
    from hub.messages import UserUtterance

    b = Brain(BrainConfig.demo())
    b.handle(UserUtterance(ts=10, text="Help, am I?"))
    assert b.mode == "ok"
    b.handle(UserUtterance(ts=20, text="Help me"))
    assert b.mode == "fall_alert"


def test_garbled_check_in_does_not_trigger_a_fall():
    b = Brain(BrainConfig())
    assert say(b, 100, "Help, am I?") == []
    assert "heart" in spoken(say(b, 101, "Jonathan, help, am I?"))
    assert mode(say(b, 102, "Help!")) == "fall_alert"


def test_a_sentence_that_asks_nothing_does_not_reopen_the_window_when_it_ends():
    """speech_finished used to reopen the window after ANY sentence once a window had ever been open (the old,
    expired `_listen_until` was still truthy): a greeting then made the next bit of room talk an "answer"."""
    from hub.messages import PresenceEvent

    b = Brain(CFG)
    say(b, 100, "Jonathan")                                    # a window, long over by 200
    b.speech_finished(103)
    b.handle(PresenceEvent(ts=200, x=0.0))                   # "Good ..., it's lovely to see you": asks nothing
    b.speech_finished(204)
    assert b.expecting_reply(206) is False
    assert say(b, 206, "so anyway") == []


def test_the_chat_fallback_sorry_does_not_open_the_reply_window():
    """The model was slow, so "Sorry, I didn't catch that" is said instead: like the rules' own "sorry" it asks
    nothing, and room talk after it must not get a reply."""
    from hub.brain import SORRY
    from hub.messages import LlmReply, LlmRequest

    b = Brain(BrainConfig(llm=True, listen_window_s=12))
    req = [m for m in say(b, 100, "Jonathan, tell me a joke") if isinstance(m, LlmRequest)][0]
    assert req.fallback == SORRY
    b.handle(LlmReply(ts=102, ref=req.ref, kind="chat", text=SORRY, from_model=False))
    b.speech_finished(103)
    assert b.expecting_reply(104) is False
