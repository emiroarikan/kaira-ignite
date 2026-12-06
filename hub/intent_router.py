"""Second chance for speech the rules (hub/intent.py) did not understand. T-38.

    INTENT_BACKEND = rules (default: nothing changes) | fuzzy | gemma

The rules stay first and they alone decide everything about safety (help, call, stop, yes, no, "I'm okay"). Only when
they say `unknown` is the router asked, and it can only answer with one of the harmless commands below, worded as a
plain sentence the rules understand. So the brain does not change: `refine("less around me")` returns
"what's around me", and the brain parses that as it would have parsed it from the person. The result is parsed
again before it is used; anything that is not one of ALLOWED goes back as the original text.

- fuzzy: no model. Closest example sentence by letter similarity: it repairs what Whisper tiny hears ("Cup, am I?",
  "Less around"), and takes "where's mah fone" for "where is my phone". Microseconds, no download.
- gemma: a small function-calling model (FunctionGemma 270M, GGUF) through llama-cpp-python, which decides which
  function to call. EXPERIMENTAL: written for the format, never run against the real model here (the weights are
  gated, the package is not in requirements.txt). Falls back to the fuzzy router when it is not there or unsure.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import re
from typing import Optional, Protocol

from .intent import normalise, parse

log = logging.getLogger(__name__)

# What a router may produce. help, call, stop, yes, no, im_ok are not here: they are the rules' alone.
ALLOWED = ("describe", "find", "check_in", "relax")

EXAMPLES: dict[str, tuple[str, ...]] = {
    "describe": ("what's around me", "what is around me", "what can you see", "what do you see", "what's in front of me",
                 "look around", "describe the room", "what is near me", "tell me what is here"),
    "check_in": ("how am i", "how am i doing", "how is my heart", "what is my heart rate", "check on me",
                 "how is my pulse", "am i okay"),
    "relax": ("let's breathe", "lets breathe", "breathe with me", "help me breathe", "i want to breathe", "help me relax", "calm me down",
              "i feel stressed", "i feel anxious"),
}
CANONICAL = {"describe": "what's around me", "check_in": "how am i", "relax": "let's breathe"}
FIND_PREFIXES = ("where is my", "where are my", "where is the", "find my", "have you seen my", "i lost my",
                 "i can't find my", "where did i put my", "where did i leave my")


def _sim(a: str, b: str) -> float:
    """Letter similarity, also word by word (a missing or wrong word hurts less than in a whole-string ratio)."""
    whole = difflib.SequenceMatcher(None, a, b).ratio()
    wa, wb = a.split(), b.split()
    if not wa or not wb:
        return whole
    per = sum(max(difflib.SequenceMatcher(None, x, y).ratio() for y in wb) for x in wa) / len(wa)
    return 0.6 * whole + 0.4 * per * min(1.0, len(wa) / len(wb))


class IntentRouter(Protocol):
    def route(self, text: str) -> Optional[str]:
        """A plain command sentence for text the rules did not understand, or None."""


class FuzzyRouter:
    def __init__(self, threshold: float = 0.8, margin: float = 0.04) -> None:
        self.threshold, self.margin = threshold, margin

    def route(self, text: str) -> Optional[str]:
        t = normalise(text)
        if not t:
            return None
        words = t.split()
        for pre in FIND_PREFIXES:                       # "wear is my fone": the start is the verb, the rest the thing
            n = len(pre.split())
            if len(words) > n and _sim(" ".join(words[:n]), pre) >= self.threshold + 0.05:
                obj = " ".join(words[n:])
                return f"where is my {obj}"
        scored = sorted(((max(_sim(t, e) for e in ex), kind) for kind, ex in EXAMPLES.items()), reverse=True)
        best = scored[0]
        if best[0] >= self.threshold and (len(scored) == 1 or best[0] - scored[1][0] >= self.margin):
            return CANONICAL[best[1]]
        return None


# ---------------------------------------------------------------------------------------------- FunctionGemma
TOOLS = [
    {"type": "function", "function": {"name": "describe_surroundings", "description": "Tell the person what is around them.",
                                       "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "find_object", "description": "Say where an object is (phone, cup, keys...).",
                                       "parameters": {"type": "object", "properties": {"target": {"type": "string"}},
                                                      "required": ["target"]}}},
    {"type": "function", "function": {"name": "check_heart", "description": "Tell the person how their heart rate is.",
                                       "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "start_breathing", "description": "Start the calming breathing exercise.",
                                       "parameters": {"type": "object", "properties": {}}}},
]
SYSTEM = ("You route what a person says to a home companion robot to exactly one function. "
          "If the sentence is none of these requests, call nothing.")
_FUNCTION_TO_SENTENCE = {"describe_surroundings": CANONICAL["describe"], "check_heart": CANONICAL["check_in"],
                         "start_breathing": CANONICAL["relax"]}
# FunctionGemma writes  <start_function_call>call:find_object{target:<escape>phone<escape>}<end_function_call>
_CALL = re.compile(r"call:\s*(?P<name>\w+)\s*\{(?P<args>.*?)\}", re.S)


def sentence_from_call(name: str, args: dict) -> Optional[str]:
    if name == "find_object":
        target = normalise(str(args.get("target", "")))
        return f"where is my {target}" if target else None
    return _FUNCTION_TO_SENTENCE.get(name)


def parse_model_output(msg: dict) -> Optional[str]:
    """A llama-cpp chat message -> a command sentence. Understands OpenAI-style tool_calls and the model's own text."""
    for call in msg.get("tool_calls") or []:
        fn = call.get("function", {})
        args = fn.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                args = {}
        return sentence_from_call(fn.get("name", ""), args if isinstance(args, dict) else {})
    m = _CALL.search(msg.get("content") or "")
    if m:
        args = {k.strip(): v.replace("<escape>", "").strip() for k, v in
                (p.split(":", 1) for p in re.split(r",(?![^<]*<escape>)", m.group("args")) if ":" in p)}
        return sentence_from_call(m.group("name"), args)
    return None


class GemmaRouter:
    def __init__(self, model_path: str, fallback: Optional[IntentRouter] = None, n_threads: int = 2, llm=None) -> None:
        self.model_path, self.fallback, self.n_threads = model_path, fallback, n_threads
        self._llm = llm

    def _load(self):
        if self._llm is None:
            from llama_cpp import Llama  # lazy: optional, not in requirements.txt

            self._llm = Llama(model_path=self.model_path, n_ctx=1024, n_threads=self.n_threads, verbose=False)
            log.info("intent model loaded: %s", self.model_path)
        return self._llm

    def route(self, text: str) -> Optional[str]:
        try:
            out = self._load().create_chat_completion(
                messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
                tools=TOOLS, tool_choice="auto", temperature=0.0, max_tokens=64)
            found = parse_model_output(out["choices"][0]["message"])
        except Exception as e:  # no package, no model file, a bad answer: the fuzzy router is still there
            log.warning("intent model failed (%s: %s); using the fuzzy router", type(e).__name__, e)
            found = None
        if found is None and self.fallback is not None:
            return self.fallback.route(text)
        return found


# ---------------------------------------------------------------------------------------------- the guarded entry
class Refiner:
    """`refine(text)`: the text to give the brain. Returns the text unchanged unless the rules did not understand it and
    the router found one of ALLOWED, in which case it is the plain sentence (with the wake word kept if it was said)."""

    def __init__(self, router: Optional[IntentRouter]) -> None:
        self.router = router

    def refine(self, text: str) -> str:
        if self.router is None:
            return text
        i = parse(text)
        if i.kind != "unknown" or not i.text:
            return text
        try:
            said = self.router.route(i.text)
        except Exception:  # noqa: BLE001 - a broken router must never swallow what the person said
            log.exception("intent router failed for %r: using the text as heard", text)
            return text
        if not said:
            return text
        new = ("jonathan " if i.addressed else "") + said
        checked = parse(new)
        if checked.kind not in ALLOWED:                 # never trust the router with anything else
            log.warning("intent router gave %r for %r: ignored", said, text)
            return text
        log.info("intent router: %r -> %r", text, new)
        return new


def get_refiner(backend: Optional[str] = None) -> Refiner:
    backend = (backend or os.environ.get("INTENT_BACKEND", "rules")).lower()
    threshold = float(os.environ.get("INTENT_THRESHOLD", "0.8"))
    if backend == "rules":
        return Refiner(None)
    if backend == "fuzzy":
        return Refiner(FuzzyRouter(threshold))
    if backend == "gemma":
        path = os.environ.get("INTENT_MODEL", "models/functiongemma/functiongemma-270m-it-Q8_0.gguf")
        return Refiner(GemmaRouter(path, fallback=FuzzyRouter(threshold)))
    raise ValueError(f"unknown INTENT_BACKEND {backend!r} (rules | fuzzy | gemma)")
