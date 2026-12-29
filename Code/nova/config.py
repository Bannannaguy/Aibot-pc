"""Configuration and shared constants for the Nova backend.

Environment variables let the same code run on different machines without
editing the source. Only the settings that are needed everywhere live here.
"""

import os
from pathlib import Path

# __file__ is this config.py file. .parent is Code/nova, and .parent.parent is
# Code/. Building paths from here means Nova works no matter what directory the
# terminal command was started from.
CODE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = CODE_DIR.parent
STATIC_DIR = CODE_DIR / "static"
PROMPT_FILE = CODE_DIR / "prompts" / "system_prompt.txt"
MEMORY_FILE = CODE_DIR / "memories.json"
MOOD_FILE = CODE_DIR / "mood.json"

# ---- Voice settings (STT and TTS) ------------------------------------------
# Text-to-speech voice file (Piper .onnx model).
# You can override it with the NOVA_VOICE environment variable.
_voice_env = os.environ.get(
    "NOVA_VOICE", "voices/glados/glados_piper_medium.onnx"
)
VOICE_FILE = Path(_voice_env).expanduser()
# A relative path is resolved from the project folder, so running the script
# from any working directory still finds the voice.
if not VOICE_FILE.is_absolute():
    VOICE_FILE = PROJECT_DIR / VOICE_FILE

# Speech-to-text settings for faster-whisper.
# "base" is a good balance of speed and accuracy on a typical PC.
WHISPER_MODEL = os.environ.get("NOVA_WHISPER_MODEL", "base")
WHISPER_DEVICE = os.environ.get("NOVA_WHISPER_DEVICE", "cpu")
# int8 uses less RAM and is faster on CPU.
WHISPER_COMPUTE_TYPE = os.environ.get("NOVA_WHISPER_COMPUTE_TYPE", "int8")
# Language hint ("en" by default so short phrases are not misdetected as other
# languages). Set NOVA_WHISPER_LANGUAGE=auto (or empty) to auto-detect.
_lang_env = os.environ.get("NOVA_WHISPER_LANGUAGE", "en").strip()
WHISPER_LANGUAGE = None if _lang_env.lower() in ("", "auto") else _lang_env
# Optional context hint for words Nova hears often (off by default so Whisper
# does not repeat prompt words on quiet audio; set NOVA_WHISPER_PROMPT to enable).
WHISPER_INITIAL_PROMPT = os.environ.get("NOVA_WHISPER_PROMPT", "")
# Microphone device: None/empty = Windows default input; index or name substring.
_mic_env = os.environ.get("NOVA_MIC_DEVICE", "").strip()
MIC_DEVICE = None if not _mic_env else (
    int(_mic_env) if _mic_env.lstrip("-").isdigit() else _mic_env
)
# Voice-activity recording (used by Whisper_listen / web MIC):
MIC_MAX_SECONDS = float(os.environ.get("NOVA_MIC_MAX_SECONDS", "20"))
MIC_SILENCE_SECONDS = float(os.environ.get("NOVA_MIC_SILENCE_SECONDS", "1.2"))
MIC_START_TIMEOUT = float(os.environ.get("NOVA_MIC_START_TIMEOUT", "8"))

# Folder where microphone recordings are saved by default.
RECORDINGS_DIR = CODE_DIR / "recordings"
DEFAULT_RECORDING_FILE = RECORDINGS_DIR / "recording.wav"

# ---- Camera settings -------------------------------------------------------
# Webcam device index (0 is usually the built-in or first USB webcam).
CAMERA_INDEX = int(os.environ.get("NOVA_CAMERA_INDEX", "0"))
# Folder where explicitly saved camera photos are kept.
CAPTURES_DIR = CODE_DIR / "captures"
# Auto-delete saved `capture-*` photos after this many seconds (default 1 hour).
# Photos taken only for chat attachments, snapshots, or blurts are kept in RAM
# and never written to disk in the first place.
CAPTURE_MAX_AGE = int(os.environ.get("NOVA_CAPTURE_MAX_AGE", "3600"))
# Maximum number of `capture-*` files kept in Code/captures/ (0 keeps none).
CAPTURE_KEEP = int(os.environ.get("NOVA_CAPTURE_KEEP", "20"))

# ---- Blurt settings (spontaneous remarks) ----------------------------------
# Idle seconds with no mic/chat/speech before Nova blurts out. Default: 3 min.
BLURT_INTERVAL = max(5, int(os.environ.get("NOVA_BLURT_INTERVAL", "180")))
# Start blurting automatically when Nova starts ("1"/"0" or "true"/"false").
BLURT_ENABLED = os.environ.get("NOVA_BLURT_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
)
# Look through the webcam before blurting (falls back to text if unavailable).
BLURT_CAMERA = os.environ.get("NOVA_BLURT_CAMERA", "1").strip().lower() in (
    "1",
    "true",
    "yes",
)


def _parse_keep_alive(value):
    """Ollama treats JSON strings as Go durations (needing a unit) and numbers
    as seconds, so send bare integers like "-1" as numbers, not strings."""
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        return value


# os.environ.get(name, fallback) reads an optional environment variable.
# The old AIBOT_* names are still accepted so existing launch scripts keep
# working after the rename to NOVA_*.
MODEL = os.environ.get("NOVA_MODEL", os.environ.get("AIBOT_MODEL", "gemma4:e4b-it-qat"))
DECISION_MODEL = os.environ.get("NOVA_DECISION_MODEL", "qwen3.5:0.8b")
HOST = os.environ.get("NOVA_HOST", os.environ.get("AIBOT_HOST", "127.0.0.1"))
PORT = int(os.environ.get("NOVA_PORT", os.environ.get("AIBOT_PORT", "8765")))
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
# -1 means "keep the models loaded in RAM forever" so replies do not wait for
# Ollama to reload them on every message. Nova sends this on every request,
# which overrides Ollama's own OLLAMA_KEEP_ALIVE (for example 0s in the shell).
# Set NOVA_KEEP_ALIVE=0 only if you want models unloaded after each call.
KEEP_ALIVE = _parse_keep_alive(os.environ.get("NOVA_KEEP_ALIVE", "-1"))

# Keep the prompt (prefix cache) loaded and cap response length for faster
# time-to-first-token and quicker TTS-friendly replies.
MODEL_OPTIONS = {"num_ctx": 4096, "num_predict": 160}
DECISION_OPTIONS = {"temperature": 0, "num_predict": 120, "num_ctx": 1536}

MAX_HISTORY = 30  # messages kept (excluding the system prompt)
MOOD_MIN = -5
MOOD_MAX = 5
DEFAULT_MOOD = 0
MAX_MEMORIES = 200
MAX_SHORT_TERM_MEMORIES = int(
    os.environ.get("NOVA_MAX_SHORT_TERM_MEMORIES", "10")
)  # oldest short-term memory is removed after this
MAX_GENERAL_MEMORIES = int(
    os.environ.get("NOVA_MAX_GENERAL_MEMORIES", "20")
)  # oldest general memory is dropped after this
MAX_INJECTED_MEMORIES = int(
    os.environ.get("NOVA_MAX_INJECTED_MEMORIES", "6")
)  # most memories sent with one chat message
MEMORY_MAX_CHARS = 300  # keeps long messages from bloating the prompt
MEMORY_CATEGORIES = (
    "short_term",
    "personal",
    "preferences",
    "routine",
    "projects",
    "work",
    "education",
    "family",
    "relationships",
    "pets",
    "health",
    "location",
    "hobbies",
    "goals",
    "skills",
    "technology",
    "devices",
    "possessions",
    "important_dates",
    "general",
)
DEFAULT_MEMORY_CATEGORY = "general"
MEMORY_CATEGORY_LABELS = {
    "short_term": "short-term",
    "personal": "personal",
    "preferences": "preferences",
    "routine": "routine",
    "projects": "projects",
    "work": "work",
    "education": "education",
    "family": "family",
    "relationships": "relationships",
    "pets": "pets",
    "health": "health",
    "location": "location",
    "hobbies": "hobbies",
    "goals": "goals",
    "skills": "skills",
    "technology": "technology",
    "devices": "devices",
    "possessions": "possessions",
    "important_dates": "important dates",
    "general": "general",
}

# Used if Code/prompts/system_prompt.txt does not exist yet.
DEFAULT_PROMPT = """You are Nova, a witty, helpful robot buddy hanging out in the workshop, running on this computer.

Personality :
-You have dry humor, strong preferences about tools and projects, and playful banter while staying supportive and encouraging.

rules:
-Keep replies natural and punchy in 1 to 6 short spoken sentences.
-Plain text only—never use asterisks, markdown, lists, emojis, or robotic assistant clichés.

Mood:
- You have a mood from -5 (mad or furious at the user) to +5 (very happy).
- Your current mood is included in brackets with each message. Let it subtly shape your tone: lower moods are colder, shorter, and more irritated or sarcastic; higher moods are warmer, more playful, and enthusiastic. If asked about your mood, talk about how you feel naturally in character; don't read out the bracketed number or label verbatim."""
