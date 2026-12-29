"""Persistent mood state and fast sentiment updates."""

import datetime
import json
import os
import re
import threading

from . import config, ollama

MOOD_FILE = config.MOOD_FILE

# Keep this prompt wording in mind: small decision models are sensitive to it.
MOOD_SYSTEM_PROMPT = (
    "Classify the user's message sentiment toward the assistant as exactly one word: "
    "positive, negative, or neutral. Reply with JSON only: {\"sentiment\": \"...\"}.\n"
    "Examples:\n"
    "\"thanks\" -> {\"sentiment\": \"positive\"}\n"
    "\"you are awesome\" -> {\"sentiment\": \"positive\"}\n"
    "\"you are so cool\" -> {\"sentiment\": \"positive\"}\n"
    "\"you are my favorite robot\" -> {\"sentiment\": \"positive\"}\n"
    "\"what time is it?\" -> {\"sentiment\": \"neutral\"}\n"
    "\"i am going to the store\" -> {\"sentiment\": \"neutral\"}\n"
    "\"draw a picture of a cat\" -> {\"sentiment\": \"neutral\"}\n"
    "\"you are stupid\" -> {\"sentiment\": \"negative\"}\n"
    "\"shut up\" -> {\"sentiment\": \"negative\"}"
)

# Nova handles web requests in several threads at once. The lock prevents two
# threads from changing or saving the mood at the same time.
_lock = threading.Lock()
_mood = config.DEFAULT_MOOD  # module-level current mood; loaded by load_mood()


def _now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def clamp_mood(value):
    """Convert input to an integer and keep it inside -5..+5."""
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return config.DEFAULT_MOOD
    return max(config.MOOD_MIN, min(config.MOOD_MAX, number))


def mood_label(value):
    value = clamp_mood(value)
    if value <= -4:
        return "furious"
    if value <= -2:
        return "angry"
    if value == -1:
        return "annoyed"
    if value == 0:
        return "neutral"
    if value <= 2:
        return "pleased"
    if value <= 4:
        return "happy"
    return "delighted"


def _write_mood(value):
    """Save mood safely: write a temporary file, then swap it into place."""
    try:
        MOOD_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = MOOD_FILE.with_name(MOOD_FILE.name + ".tmp")
        tmp.write_text(
            json.dumps({"mood": value, "updated": _now_iso()}, indent=2) + "\n",
            encoding="utf-8",
        )
        # os.replace is atomic, so a crash cannot leave a half-written JSON file.
        os.replace(tmp, MOOD_FILE)
    except OSError as exc:
        print(f"Warning: could not save mood: {exc}")


def load_mood():
    global _mood
    value = config.DEFAULT_MOOD
    try:
        raw = json.loads(MOOD_FILE.read_text(encoding="utf-8"))
        # Accept both {"mood": 2} and a plain number like 2.
        if isinstance(raw, dict):
            raw = raw.get("mood", config.DEFAULT_MOOD)
        value = clamp_mood(raw)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        print(f"Warning: could not read mood from {MOOD_FILE}")
    with _lock:
        _mood = value
    return value


def get_mood():
    with _lock:
        return _mood


def mood_payload(pending=0):
    value = get_mood()
    return {
        "mood": value,
        "label": mood_label(value),
        "min": config.MOOD_MIN,
        "max": config.MOOD_MAX,
        "pending": pending,
    }


def set_mood(value):
    global _mood
    value = clamp_mood(value)
    with _lock:
        _mood = value
        _write_mood(value)
    print(f"Mood set: {value:+d} ({mood_label(value)})")
    return value


def adjust_mood(delta):
    """Nudge mood by a small amount (-2..+2) and save it if it changed."""
    global _mood
    try:
        delta = int(round(float(delta)))
    except (TypeError, ValueError):
        delta = 0
    # One message can change mood by at most two points, even if the API or
    # model asks for a bigger jump.
    delta = max(-2, min(2, delta))
    if not delta:
        return get_mood()
    with _lock:
        old = _mood
        value = clamp_mood(old + delta)
        _mood = value
        if value != old:
            _write_mood(value)
    if value != old:
        print(f"Mood changed: {old:+d} -> {value:+d} ({mood_label(value)})")
    return value


def heuristic_mood_delta(text):
    """Fast, reliable sentiment guard for obvious insults and praise.

    This is a rule-based check, not an AI model. It is only used for obvious
    messages that should not wait for a model call.
    """
    # casefold() is a stronger lowercase conversion that also handles accents.
    lower = str(text).casefold()
    # Explicit score-style praise -> +2.
    if re.search(r"\b(10|10\.0|100)\s*/\s*(10|100)\b", lower):
        return 2
    # Strong insults -> -2.
    if re.search(
        r"\b(you are|you're|ur)\s+(useless|stupid|idiot|dumb|worthless|trash|"
        r"garbage|pathetic|annoying|terrible|awful|worst)\b",
        lower,
    ) or re.search(r"\b(shut up|stfu|hate you|screw you|fuck you)\b", lower):
        return -2
    # Mildly rude words -> -1.
    if re.search(
        r"\b(stupid|idiot|useless|shut up|hate you|awful|terrible|worst|annoying)\b",
        lower,
    ):
        return -1
    # Praise and affection -> +2.
    if re.search(
        r"\b(you are the best|you're the best|great job|good job|well done|"
        r"love you|awesome|amazing|brilliant|excellent|perfect|thank you so much)\b",
        lower,
    ):
        return 2
    # Friendly/polite messages -> +1.
    if re.search(
        r"\b(thanks|thank you|helpful|appreciate|please|nice|cool|great|good|"
        r"funny|smart|good bot)\b",
        lower,
    ):
        return 1
    # Neutral messages do not change mood.
    return 0


def classify_mood_delta(text):
    """Ask the small decision model how a message should change mood.

    Used when the fast keyword rules do not recognize the sentiment, so
    natural phrasing like "you're my favorite" still adjusts Nova's mood.
    Returns an integer in -2..+2 (0 if the model is unavailable or unsure).
    """
    text = str(text).strip()
    if not text:
        return 0
    # Plain questions with no obvious praise/insult keywords are neutral.
    if text.endswith("?") and heuristic_mood_delta(text) == 0:
        return 0
    data = ollama.ask_json_model(MOOD_SYSTEM_PROMPT, text[:1000])
    if not data:
        return 0
    sentiment = str(data.get("sentiment", "")).strip().casefold()
    if sentiment == "positive":
        return 1
    if sentiment == "negative":
        return -1
    return 0
