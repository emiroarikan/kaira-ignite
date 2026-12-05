# Decisions, superseded entries

Full text of entries that a later decision replaced, moved verbatim from `DECISIONS.md`. The stub there keeps the ID, title and status.

## D-003: Voice runs locally by default; ElevenLabs is optional
- **Date:** 2026-12-04
- **Status:** superseded by D-007
- **Decision:** Text to speech sits behind one interface (`voice/`, see `docs/INTERFACES.md`) with swappable backends:
  1. `piper`: default, offline neural TTS on the Jetson.
  2. `elevenlabs`: used only if we get an API key from the partner.
  3. `espeak`: robotic last-resort fallback that always works.
  4. `mock`: writes the text to the log, for development.

  The backend is chosen with `TTS_BACKEND` in `.env`.
- **Why:** We may not get an ElevenLabs key. Venue Wi-Fi is unreliable. Local voice has lower latency and a better privacy story for elderly users.
- **Alternatives:** Kokoro (more natural voice, heavier, worth a try if the Jetson keeps up), Coqui XTTS (too heavy), a phone's built-in TTS.
- **Speech to text:** same pattern. Default is local Whisper (`faster-whisper` or `whisper.cpp`), with a `mock` backend. Not needed for the first slice.

## D-009: Voice can play in the earphone through the phone relay (superseded by D-020)
- **Date:** 2026-12-04
- **Status:** superseded by D-020
- **Decision:** Besides the station speaker (D-006), the hub can send synthesized speech to the earable with the WebSocket `store_sound` and `play_sound` calls. The station speaker stays as the fallback.
- **Why:** Speech in the ear suits visually impaired users better and needs no LE Audio phone. Limits on size and latency are unknown.
- **Consequence:** Accept after T-16 shows it works. Does not replace D-006 until then.
