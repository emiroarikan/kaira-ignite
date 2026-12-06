"""Scoped language model for chat, scene wording, and optional visual fallback.

    LLM_BACKEND = templates (default: nothing is sent anywhere) | claude | elevenlabs | mock

The hub sends three kinds of requests:
- "describe": the template answer about the room is reworded warmly. The facts (things, directions, distances) come
  from the world model and must stay as they are; the model only changes the words.
- "chat": speech the rules do not understand (small talk, "what day is it", "tell me something nice").
- "vision": an optional second ElevenLabs agent receives a recent image for a visual question the hub cannot answer.

Help, falls, calls, metric find directions, reminders and heart-rate numbers stay in the hub: those stay fixed templates, so safety
never waits for the network. Every request has a fallback sentence; if the model is off, slow (`LLM_TIMEOUT_S`, default
1.5 s) or fails, the fallback is said instead.

ClaudeLLM calls the Messages API with the standard library only (same pattern as voice/cloud.py: no new package on the
Jetson, a kept-open HTTPS connection on one worker thread). Key: LLM_API_KEY or ANTHROPIC_API_KEY in .env, never logged.

ElevenLabsLLM needs no Anthropic key: it talks to an ElevenLabs agent (created in their dashboard with the Jonathan system
prompt, `SYSTEM` below, and a Claude model chosen there) through the text conversation API (alpha). It uses the
ELEVENLABS_API_KEY we already have plus ELEVENLABS_AGENT_ID. Each answer gets a fresh conversation, made in advance
after the previous answer. The hub can include recent dialogue in follow-up requests.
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
import uuid
from dataclasses import replace
from typing import Callable, Optional, Protocol

from .messages import LlmReply, LlmRequest

log = logging.getLogger(__name__)

HOST = "api.anthropic.com"
API_VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-haiku-5-5"  # the fast Haiku: the answer is spoken, latency matters more than depth

SYSTEM = """You are Jonathan, a small, warm companion robot on a table in the home of an older person who may not see well.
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
Say the same thing again, warmly and naturally, as Jonathan. Keep every object, every direction (left, right, ahead,
behind) and every distance exactly as given; do not add, drop or guess anything. Answer with the sentence only."""

CHAT = """{context}
The person just said: "{text}"
Answer as Jonathan. Answer with the spoken reply only."""


VISION = """Recent context: {context}
Current request: "{text}"
Use the attached current camera image to answer in one or two short sentences. Only name what is clearly visible.
If the requested object is unclear or outside the image, say you cannot confirm it. If visible, say where it is
relative to another visible object or within the image. Never give a distance or walking directions."""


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
    """ElevenLabs text conversations, with an image attachment for visual fallback."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        agent_id: Optional[str] = None,
        timeout_s: float = 1.5,
        connection_factory=None,
        vision_agent_id: Optional[str] = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("ELEVENLABS_API_KEY", "")
        self.agent_id = agent_id or os.environ.get("ELEVENLABS_AGENT_ID", "")
        if not self.api_key:
            raise ValueError("ELEVENLABS_API_KEY is not set (.env)")
        if not self.agent_id:
            raise ValueError("ELEVENLABS_AGENT_ID is not set (.env): create an agent in the ElevenLabs dashboard")
        self.vision_agent_id = (
            vision_agent_id
            if vision_agent_id is not None
            else os.environ.get("ELEVENLABS_VISION_AGENT_ID", "")
        )
        self.model = f"ElevenLabs agent {self.agent_id[:8]}..."
        self.timeout_s = timeout_s
        self._factory = connection_factory or self._https
        self._conn: Optional[http.client.HTTPConnection] = None  # used from one worker thread only
        self._conversation: Optional[str] = None

    def _https(self) -> http.client.HTTPConnection:
        from voice.cloud import HOST as ELEVEN_HOST
        from voice.cloud import tls_context

        return http.client.HTTPSConnection(ELEVEN_HOST, timeout=self.timeout_s, context=tls_context())

    def _post(
        self, path: str, payload: dict, timeout_s: float | None = None
    ) -> tuple[int, dict]:
        return self._request(
            path, json.dumps(payload).encode(), "application/json", timeout_s
        )

    def _request(
        self,
        path: str,
        body: bytes,
        content_type: str,
        timeout_s: float | None = None,
    ) -> tuple[int, dict]:
        headers = {"xi-api-key": self.api_key, "content-type": content_type}
        for attempt in (0, 1):
            fresh = self._conn is None
            if fresh:
                self._conn = self._factory()
            try:
                deadline = self.timeout_s if timeout_s is None else timeout_s
                self._conn.timeout = deadline
                sock = getattr(self._conn, "sock", None)
                if sock is not None:
                    sock.settimeout(deadline)
                self._conn.request("POST", path, body=body, headers=headers)
                r = self._conn.getresponse()
                raw = r.read()
                try:
                    return r.status, json.loads(raw) if raw else {}
                except ValueError:
                    return r.status, {"raw": raw[:200].decode(errors="replace")}
            except (http.client.HTTPException, OSError) as exc:
                conn, self._conn = self._conn, None
                conn.close()
                if (
                    fresh
                    or attempt
                    or (timeout_s is not None and isinstance(exc, TimeoutError))
                ):
                    raise
        raise RuntimeError("unreachable")

    def _new_conversation(self, agent_id: str) -> str:
        status, data = self._post(
            "/v1/convai/conversations",
            {"agent": {"type": "persisted", "agent_id": agent_id}},
        )
        if status >= 400 or not data.get("conversation_id"):
            raise RuntimeError(f"ElevenLabs conversation HTTP {status}")
        return data["conversation_id"]

    def prepare(self) -> None:
        """Make the next text conversation off the critical path."""
        if self._conversation is None:
            self._conversation = self._new_conversation(self.agent_id)

    warm_up = prepare

    def _upload_frame(self, conversation: str, frame: bytes) -> str:
        boundary = uuid.uuid4().hex
        header = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="room.jpg"\r\n'
            "Content-Type: image/jpeg\r\n\r\n"
        ).encode()
        body = header + frame + f"\r\n--{boundary}--\r\n".encode()
        status, data = self._request(
            f"/v1/convai/conversations/{conversation}/files",
            body,
            f"multipart/form-data; boundary={boundary}",
        )
        if status >= 400 or not data.get("file_id"):
            raise RuntimeError(f"ElevenLabs image upload HTTP {status}")
        return data["file_id"]

    def reply(self, req: LlmRequest) -> Optional[str]:
        if req.kind == "vision":
            if not self.vision_agent_id or not req.frame:
                return None
            conversation = self._new_conversation(self.vision_agent_id)
            file_id = self._upload_frame(conversation, req.frame)
            content = [
                {
                    "type": "text",
                    "text": VISION.format(text=req.text, context=req.context),
                },
                {"type": "file", "source": {"type": "file_id", "file_id": file_id}},
            ]
        else:
            self.prepare()
            conversation, self._conversation = self._conversation, None
            prompt = (
                DESCRIBE.format(text=req.text)
                if req.kind == "describe"
                else CHAT.format(text=req.text, context=req.context or "")
            )
            content = [{"type": "text", "text": prompt}]
        status, data = self._post(
            f"/v1/convai/conversations/{conversation}/messages",
            {
                "input": [{"type": "user_message", "content": content}],
                "background": False,
            },
            timeout_s=max(self.timeout_s, 5.0) if req.kind == "vision" else None,
        )
        if status >= 400:
            log.warning("ElevenLabs agent HTTP %s", status)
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


async def serve(
    llm: LLM,
    requests: "asyncio.Queue[LlmRequest]",
    publish,
    timeout_s: float = 1.5,
    context_frame: Callable[[], bytes | None] | None = None,
) -> None:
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
            deadline = max(timeout_s, 5.0) if req.kind == "vision" else timeout_s
            try:
                if req.kind == "vision" and context_frame is not None:
                    req = replace(req, frame=context_frame())
                if req.kind != "vision" or req.frame:
                    text = await asyncio.wait_for(
                        loop.run_in_executor(pool, llm.reply, req), deadline
                    )
            except asyncio.TimeoutError:
                log.warning(
                    "language model slower than %.1f s: saying the template", deadline
                )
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
