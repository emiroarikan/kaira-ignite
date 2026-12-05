"""Sentences the station says word for word. `scripts/prebake_voice.py` renders them once with the cloud voice,
so they play in that voice even without internet (the cache in models/tts_cache/). Keep in step with hub/brain.py:
a sentence missing here still works, it is just synthesised (or falls back) when first said."""

FIXED = [
    # safety: these must never wait for the network
    "Oh! Are you alright? If you can, tap I'm okay.",
    "Can you hear me? If you're alright, tap I'm okay.",
    "I'm here. Shall I call for help? Say yes, or tap I'm okay.",
    "I'm calling someone to help you now. Stay still, you're not alone.",
    "Of course. I'm calling for help now.",
    "Oh, I'm so glad you're okay. I'll stay right here.",
    # everyday
    "Good morning! It's lovely to see you.", "Good afternoon! It's lovely to see you.",
    "Good evening! It's lovely to see you.", "Hello! It's lovely to see you.",
    "Alright. I'm here whenever you need me.", "Good. I'm glad to hear it.", "Lovely, thank you.",
    "You're welcome.", "Yes? I'm listening.", "What would you like me to find?",
    "Sorry, I didn't catch that. You can ask me what's around, or where your phone is.",
    "Let's finish this first. Tap I'm okay when you're ready.",
    "I'm here with you. I can't feel your heartbeat right now. Is the earphone in?",
    "I'm sorry, my eyes aren't ready yet. Ask me again a little later.",
    "I can't see anything I recognise right now.",
    # stress and breathing
    "Your heart is racing a little. That's alright, I'm here. Let's slow down together.",
    "Breathe in slowly through your nose, and gently out. I'm right here with you.",
    "Let's breathe together. In slowly through your nose, and gently out.",
    "Well done. Your heart is calmer now. That was lovely.",
    "That was lovely. I hope you feel a little lighter now.",
    "Let's rest there for now. I'm right here if you need me.",
    # finding things
    "You're getting close.", "You're right next to it now. Well done!",
    "A little more to your left.", "A little more to your right.",
    "A little further towards me.", "A little back, away from me.", "A little further ahead.", "A little back.",
    "I can't look for people yet, but I can tell you what I see.",
]
