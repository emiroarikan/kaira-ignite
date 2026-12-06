# Family alerts (n8n) and the ElevenLabs voice

Both are optional. Without them the station still works: on-device voice, and the call screen says the call is simulated.
Keys and URLs go only in `.env` (gitignored), never in git or chat.

## Family alert through n8n (T-18, D-016)

When the station calls for help (a fall with no answer, the call button, "help" then "yes"), `hub/notify.py` posts JSON to
`N8N_WEBHOOK_URL`. When the person then taps "I'm okay", it posts an all-clear. The JSON has a ready-to-send `text`
("🚨 Kitchen station: Margaret may need help (no answer after a fall) at 14:32. Heart rate 92 bpm. Please check on them now.")
plus the fields (`event`, `reason`, `time`, `heart_rate`, `person`, `station`) if you want to format it yourself.

Set up (about 5 minutes):

1. **Telegram bot:** in Telegram talk to `@BotFather`, `/newbot`, copy the bot token. Send any message to your new bot from the
   phone that should get the alerts, then open `https://api.telegram.org/bot<token>/getUpdates` and copy `chat.id`.
2. **n8n:** Workflows → Import from file → `docs/n8n-alert-workflow.json`. In "Message the family": add the Telegram credential
   (the bot token) and replace `PUT_THE_FAMILY_CHAT_ID_HERE` with the chat id. **Activate** the workflow.
   If the import complains, build it by hand: a **Webhook** node (POST, path `kaira-alert`) into a **Telegram → Send message**
   node with text `{{ $json.body.text }}`.
3. Copy the webhook's **Production URL** into `.env`:
   ```
   N8N_WEBHOOK_URL=https://<your-n8n>/webhook/kaira-alert
   PERSON_NAME=Margaret          # who wears the earphone, used in the message
   CONTACT_NAME=Anna             # shown on screen: "Anna has been notified"
   STATION_NAME=Kitchen station
   ```
4. Test: `python -m hub.notify --test` sends one message marked TEST. Then key `5` (call) on the station.

Other channels (WhatsApp, SMS, e-mail, a phone call service) are a change of the second node in n8n only.

## ElevenLabs voice (D-015)

`--voice elevenlabs` (or `TTS_BACKEND=elevenlabs`) speaks with ElevenLabs. Every sentence it has said once is cached in
`models/tts_cache/`, so it works offline next time; if the API is unreachable or slow, that sentence uses the on-device voice
(Piper on the Jetson, `say` on the Mac) and the cloud is not tried again for 30 s. Speech input is ElevenLabs Scribe by default (D-022); `STT_BACKEND=whisper` keeps it on-device.

```
ELEVENLABS_API_KEY=...
ELEVENLABS_VOICE_ID=          # optional; default is a calm premade voice
ELEVENLABS_MODEL=             # optional; default eleven_flash_v2_5 (low latency)
```

Before the demo, with internet: `python scripts/prebake_voice.py` renders all fixed sentences (safety prompts, greetings,
breathing, reminders) into the cache, so the important ones never depend on the venue Wi-Fi.
