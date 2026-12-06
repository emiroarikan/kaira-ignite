"""T-34: what the brain asks the language model, and what it does with the reply (no model involved)."""
from hub.brain import LOOK_LEAD_IN, SORRY, Brain, BrainConfig
from hub.messages import LlmReply, LlmRequest, SceneSnapshot, SeenObject, SpeakRequest, UiState, UserUtterance


def brain_with_a_cup(llm=True):
    b = Brain(BrainConfig(llm=llm, listen_window_s=12))
    for t in range(90, 93):
        b.handle(SceneSnapshot(ts=t, objects=[SeenObject("cup", 0.9, 0.3, 1.2)]))
    return b


def spoken(out):
    return [m.text for m in out if isinstance(m, SpeakRequest)]


def asked(out):
    return [m for m in out if isinstance(m, LlmRequest)]


def test_describe_says_a_lead_in_then_the_reworded_answer():
    b = brain_with_a_cup()
    out = b.handle(UserUtterance(ts=93, text="Jonathan, what's around me"))
    assert spoken(out) == [LOOK_LEAD_IN] and len(asked(out)) == 1
    r = asked(out)[0]
    assert r.kind == "describe" and "cup" in r.text and r.fallback == r.text
    out = b.handle(LlmReply(ts=94, ref=r.ref, kind="describe", text="I can see your cup right in front of me.",
                            from_model=True))
    assert spoken(out) == ["I can see your cup right in front of me."]
    assert [m for m in out if isinstance(m, UiState)][-1].message == "I can see your cup right in front of me."


def test_a_late_reply_after_stop_or_a_new_question_is_not_said():
    b = brain_with_a_cup()
    r1 = asked(b.handle(UserUtterance(ts=93, text="Jonathan, what's around me")))[0]
    b.handle(UserUtterance(ts=93.5, text="stop"))
    assert b.handle(LlmReply(ts=94, ref=r1.ref, kind="describe", text="late")) == []
    r2 = asked(b.handle(UserUtterance(ts=95, text="Jonathan, tell me a joke")))[0]
    r3 = asked(b.handle(UserUtterance(ts=96, text="Jonathan, sing me a song")))[0]
    assert b.handle(LlmReply(ts=97, ref=r2.ref, kind="chat", text="old")) == []    # replaced by the newer one
    assert spoken(b.handle(LlmReply(ts=97, ref=r3.ref, kind="chat", text="La la la."))) == ["La la la."]


def test_small_talk_goes_to_the_model_but_safety_never_does():
    b = brain_with_a_cup()
    out = b.handle(UserUtterance(ts=93, text="Jonathan, what day is it today?"))   # the cup is in view
    assert asked(out) and asked(out)[0].kind == "chat" and asked(out)[0].fallback == SORRY and not spoken(out)
    assert "cup" in asked(out)[0].context
    for text in ("Help!", "Jonathan, where is my cup?", "Jonathan, how am I"):
        assert not asked(b.handle(UserUtterance(ts=110, text=text))), text
    plain = brain_with_a_cup(llm=False)                                 # without a model: the template, as before
    out = plain.handle(UserUtterance(ts=100, text="Jonathan, what day is it today?"))
    assert spoken(out) == [SORRY] and not asked(out)
    assert not asked(plain.handle(UserUtterance(ts=101, text="Jonathan, what's around me")))


def test_followup_gets_one_recent_chat_exchange():
    b = brain_with_a_cup()
    first = asked(b.handle(UserUtterance(ts=93, text="Jonathan, tell me about daisies")))[
        0
    ]
    b.handle(
        LlmReply(
            ts=94,
            ref=first.ref,
            kind="chat",
            text="Daisies turn toward light.",
            from_model=True,
        )
    )
    followup = asked(b.handle(UserUtterance(ts=97, text="Do they grow indoors?")))[0]
    assert "tell me about daisies" in followup.context
    assert "Daisies turn toward light." in followup.context
    later = asked(b.handle(UserUtterance(ts=120, text="Jonathan, tell me about rabbits")))[
        0
    ]
    assert "daisies" not in later.context


def test_visual_fallback_uses_recent_questions_and_then_returns_to_text_chat():
    b = Brain(BrainConfig(llm=True, vision_llm=True))
    t = 90
    for question in (
        "Tell me a fun fact",
        "Can you tell me a joke",
        "Can you talk about dogs",
        "How is the weather",
    ):
        request = asked(b.handle(UserUtterance(ts=t, text="Jonathan, " + question)))[0]
        b.handle(
            LlmReply(
                ts=t + 1,
                ref=request.ref,
                kind="chat",
                text="Here is an answer.",
                from_model=True,
            )
        )
        t += 2
    first = asked(b.handle(UserUtterance(ts=t, text="Jonathan, find my eyeglasses")))[0]
    assert first.kind == "vision"
    assert (
        "tell me a joke" in first.context and "tell me a fun fact" not in first.context
    )
    b.handle(
        LlmReply(
            ts=t + 1,
            ref=first.ref,
            kind="vision",
            text="The eyeglasses are on the right.",
            from_model=True,
        )
    )
    follow = asked(b.handle(UserUtterance(ts=t + 2, text="What color are they?")))[0]
    assert follow.kind == "vision" and "find my eyeglasses" in follow.context
    chat = asked(b.handle(UserUtterance(ts=t + 3, text="Tell me a joke")))[0]
    assert chat.kind == "chat"
    assert not asked(b.handle(UserUtterance(ts=t + 4, text="Help!")))
