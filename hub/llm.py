"""Scoped language model (T-34, D-018): makes two kinds of answers sound less like a recording.

    LLM_BACKEND = templates (default: nothing is sent anywhere) | claude | elevenlabs | mock

Used for exactly two things, never more:
- "describe": the template answer about the room is reworded warmly. The facts (things, directions, distances) come
  from the world model and must stay as they are; the model only changes the words.
- "chat": speech the rules do not understand (small talk, "what day is it", "tell me something nice").

Never for help, falls, calls, find directions, reminders or heart-rate numbers: those stay fixed templates, so safety
never waits for the network. Every request has a fallback sentence; if the model is off, slow (`LLM_TIMEOUT_S`, default
1.5 s) or fails, the fallback is said instead.

ClaudeLLM calls the Messages API with the standard library only (same pattern as voice/cloud.py: no new package on the
Jetson, a kept-open HTTPS connection on one worker thread). Key: LLM_API_KEY or ANTHROPIC_API_KEY in .env, never logged.

ElevenLabsLLM needs no Anthropic key: it talks to an ElevenLabs agent (created in their dashboard with the Kaira system
prompt, `SYSTEM` below, and a Claude model chosen there) through the text conversation API (alpha). It uses the
ELEVENLABS_API_KEY we already have plus ELEVENLABS_AGENT_ID. Each answer gets a fresh conversation, made in advance
after the previous answer. The hub can include one previous chat exchange in a follow-up request.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import http.client
import json
import logging
import os
import re
import time
from typing import Optional, Protocol

from .messages import LlmReply, LlmRequest

log = logging.getLogger(__name__)

HOST = "api.anthropic.com"
API_VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-haiku-5-5"  # the fast Haiku: the answer is spoken, latency matters more than depth

SYSTEM = """You are Kaira, a small, warm companion robot on a table in the home of an older person who may not see well.
Everything you write is spoken aloud by a text-to-speech voice, so write plain spoken English: one or two short
sentences, at most 35 words, no lists, no markdown, no emojis, no stage directions.
Never give medical advice and never make up numbers, facts about the room, or things you cannot know.
If the person says they feel unwell, hurt, dizzy, scared or that they fell, say you are right here and that they can
say "help" and you will call someone.
You cannot do things in the world; you can tell what you see, find things, check their heartbeat, and breathe with them.
Do not use the words "stop", "quiet" or "enough": they are voice commands that cut you off, and the microphone hears
your own voice."""

DESCRIBE = """Here is what the camera sees right now, already worded correctly:
"{text}"
Say the same thing again, warmly and naturally, as Kaira. Keep every object, every direction (left, right, ahead,
behind) and every distance exactly as given; do not add, drop or guess anything. Answer with the sentence only."""

CHAT = """{context}
The person just said: "{text}"
Answer as Kaira. Answer with the spoken reply only."""


class LLM(Protocol):
    def reply(self, req: LlmRequest) -> Optional[str]:
        """The spoken text, or None to use the fallback. Blocking; runs on a worker thread."""


def clean(text: str, max_chars: int = 320) -> Optional[str]:
    """Speakable text: one line, no markdown or quotes around it; None if nothing usable is left."""
    t = re.sub(r"[*_#`>\[\]]", "", text or "")
    t = " ".join(t.split()).strip().strip('"').strip()
    if len(t) < 2 or not re.search(r"[A-Za-z]", t):
        return None
    if len(t) > max_chars:  # too long to speak: keep whole sentences that fit
        cut = t[:max_chars]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        t = cut[:end + 1] if end > 40 else None
    return t


class MockLLM:
    """For --mock runs and tests: deterministic, no network."""

    def reply(self, req: LlmRequest) -> Optional[str]:
        if req.kind == "describe":
            return "Let me tell you what I see. " + req.text
        return f"I heard you say: {req.text}. I'm only the practice voice, but I'm right here with you."


class ClaudeLLM:
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None, timeout_s: float = 1.5,
                 connection_factory=None) -> None:
        self.api_key = api_key or os.environ.get("LLM_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
        if not self.api_key:
            raise ValueError("LLM_API_KEY (or ANTHROPIC_API_KEY) is not set (.env)")
        self.model = model or os.environ.get("LLM_MODEL") or DEFAULT_MODEL
        self.timeout_s = timeout_s
        self._factory = connection_factory or self._https
        self._conn: Optional[http.client.HTTPConnection] = None  # used from one worker thread only

    def _https(self) -> http.client.HTTPConnection:
        from voice.cloud import tls_context  # certifi on macOS python.org builds

        return http.client.HTTPSConnection(HOST, timeout=self.timeout_s, context=tls_context())

    def _post(self, body: bytes) -> tuple[int, bytes]:
        headers = {"x-api-key": self.api_key, "anthropic-version": API_VERSION, "content-type": "application/json"}
        for attempt in (0, 1):
            fresh = self._conn is None
            if fresh:
                self._conn = self._factory()
            try:
                self._conn.request("POST", "/v1/messages", body=body, headers=headers)
                r = self._conn.getresponse()
                return r.status, r.read()
            except (http.client.HTTPException, OSError):
                conn, self._conn = self._conn, None
                conn.close()
                if fresh or attempt:  # a new connection failed: the network is down, use the fallback
                    raise
                # the kept connection had gone stale while idle: once more on a new one
        raise RuntimeError("unreachable")

    def warm_up(self) -> None:
        """Open the HTTPS connection now (TLS setup is 0.3-1 s on venue Wi-Fi), so the first answer does not pay it."""
        if self._conn is None:
            self._conn = self._factory()
            self._conn.connect()

    def reply(self, req: LlmRequest) -> Optional[str]:
        prompt = (DESCRIBE.format(text=req.text) if req.kind == "describe"
                  else CHAT.format(text=req.text, context=req.context or ""))
        body = json.dumps({
            "model": self.model, "max_tokens": 400, "system": SYSTEM,
            "output_config": {"effort": "low"},  # a short spoken line: low effort keeps it fast
            "messages": [{"role": "user", "content": prompt}],
        }).encode()
        status, raw = self._post(body)
        if status >= 400:
            log.warning("language model HTTP %s: %s", status, raw[:200].decode(errors="replace"))
            return None
        data = json.loads(raw)
        if data.get("stop_reason") in ("refusal", "max_tokens"):
            log.info("language model stopped (%s): using the fallback", data.get("stop_reason"))
            return None
        text = " ".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return clean(text)


class ElevenLabsLLM:
    """Text-only conversation with an ElevenLabs agent (POST /v1/convai/conversations, then .../{id}/messages)."""

    def __init__(self, api_key: Optional[str] = None, agent_id: Optional[str] = None, timeout_s: float = 1.5,
                 connection_factory=None) -> None:
        self.api_key = api_key or os.environ.get("ELEVENLABS_API_KEY", "")
        self.agent_id = agent_id or os.environ.get("ELEVENLABS_AGENT_ID", "")
        if not self.api_key:
            raise ValueError("ELEVENLABS_API_KEY is not set (.env)")
        if not self.agent_id:
            raise ValueError("ELEVENLABS_AGENT_ID is not set (.env): create an agent in the ElevenLabs dashboard")
        self.model = f"ElevenLabs agent {self.agent_id[:8]}..."
        self.timeout_s = timeout_s
        self._factory = connection_factory or self._https
        self._conn: Optional[http.client.HTTPConnection] = None  # used from one worker thread only
        self._conversation: Optional[str] = None

    def _https(self) -> http.client.HTTPConnection:
        from voice.cloud import HOST as ELEVEN_HOST
        from voice.cloud import tls_context

        return http.client.HTTPSConnection(ELEVEN_HOST, timeout=self.timeout_s, context=tls_context())

    def _post(self, path: str, payload: dict) -> tuple[int, dict]:
        body = json.dumps(payload).encode()
        headers = {"xi-api-key": self.api_key, "content-type": "application/json"}
        for attempt in (0, 1):
            fresh = self._conn is None
            if fresh:
                self._conn = self._factory()
            try:
                self._conn.request("POST", path, body=body, headers=headers)
                r = self._conn.getresponse()
                raw = r.read()
                try:
                    return r.status, json.loads(raw) if raw else {}
                except ValueError:
                    return r.status, {"raw": raw[:200].decode(errors="replace")}
            except (http.client.HTTPException, OSError):
                conn, self._conn = self._conn, None
                conn.close()
                if fresh or attempt:
                    raise
        raise RuntimeError("unreachable")

    def prepare(self) -> None:
        """Make the next conversation now (the serve loop calls it after each answer, off the critical path)."""
        if self._conversation is not None:
            return
        status, data = self._post("/v1/convai/conversations",
                                  {"agent": {"type": "persisted", "agent_id": self.agent_id}})
        if status >= 400 or not data.get("conversation_id"):
            raise RuntimeError(f"ElevenLabs conversation HTTP {status}: {str(data)[:160]}")
        self._conversation = data["conversation_id"]

    warm_up = prepare

    def reply(self, req: LlmRequest) -> Optional[str]:
        self.prepare()
        conversation, self._conversation = self._conversation, None  # one conversation per answer
        prompt = (DESCRIBE.format(text=req.text) if req.kind == "describe"
                  else CHAT.format(text=req.text, context=req.context or ""))
        status, data = self._post(f"/v1/convai/conversations/{conversation}/messages", {
            "input": [{"type": "user_message", "content": [{"type": "text", "text": prompt}]}],
            "background": False})
        if status >= 400:
            log.warning("ElevenLabs agent HTTP %s: %s", status, str(data)[:200])
            return None
        if data.get("status") not in (None, "completed"):
            log.info("ElevenLabs agent turn %s: using the fallback", data.get("status"))
            return None
        text = " ".join(o.get("text", "") for o in data.get("output", []) if o.get("role") == "agent")
        return clean(text)


def get_llm(backend: Optional[str] = None) -> Optional[LLM]:
    """None for "templates" (the brain then never asks)."""
    backend = (backend or os.environ.get("LLM_BACKEND", "templates")).lower()
    if backend in ("templates", "", "none"):
        return None
    if backend == "mock":
        return MockLLM()
    if backend == "claude":
        return ClaudeLLM(timeout_s=float(os.environ.get("LLM_TIMEOUT_S", "1.5")))
    if backend == "elevenlabs":
        return ElevenLabsLLM(timeout_s=float(os.environ.get("LLM_TIMEOUT_S", "1.5")))
    raise ValueError(f"unknown LLM_BACKEND {backend!r} (templates | claude | elevenlabs | mock)")


async def serve(llm: LLM, requests: "asyncio.Queue[LlmRequest]", publish, timeout_s: float = 1.5) -> None:
    """Answers every LlmRequest with one LlmReply: the model's text, or the fallback when it is slow or fails."""
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="llm")  # one kept connection
    loop = asyncio.get_running_loop()
    if hasattr(llm, "warm_up"):
        try:
            await asyncio.wait_for(loop.run_in_executor(pool, llm.warm_up), 5.0)
        except Exception as e:  # noqa: BLE001 - offline at start is fine: every answer has a fallback
            log.warning("language model not reachable yet (%s); answers fall back to templates until it is", e)
    try:
        while True:
            req = await requests.get()
            t0 = time.monotonic()
            text: Optional[str] = None
            try:
                text = await asyncio.wait_for(loop.run_in_executor(pool, llm.reply, req), timeout_s)
            except asyncio.TimeoutError:
                log.warning("language model slower than %.1f s: saying the template", timeout_s)
            except Exception as e:  # noqa: BLE001
                log.warning("language model failed (%s): saying the template", e)
            log.info("language model %s: %.2f s, %s", req.kind, time.monotonic() - t0, "ok" if text else "fallback")
            publish(LlmReply(ts=time.time(), ref=req.ref, kind=req.kind, text=text or req.fallback,
                             from_model=bool(text)))
            if hasattr(llm, "prepare"):  # e.g. the next ElevenLabs conversation, made while the answer is spoken
                try:
                    await asyncio.wait_for(loop.run_in_executor(pool, llm.prepare), 5.0)
                except Exception as e:  # noqa: BLE001
                    log.debug("language model prepare failed: %s", e)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
