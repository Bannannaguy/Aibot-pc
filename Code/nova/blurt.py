"""Spontaneous blurts: Nova blurts out a random remark every few minutes.

Runs on a small background thread (started by the `blurt` plug-in module).
Generated blurts are queued in memory for the web page to pick up, and can also
be fetched from Python with `Blurt_list()`.

Blurts never write to chat history, mood, or saved memories, and a failed
generation (for example when Ollama is offline) is logged to the console
instead of interrupting the user's chat.
"""

import random
import re
import threading
import time

from . import backend, camera, config, mood, ollama, stt, tts
# Varied triggers so every blurt feels different, not a repeated catchphrase.
# Varied triggers so every blurt feels different, not a repeated catchphrase.
# Strictly grounded triggers: prevents the LLM from inventing details about the screen, hardware, or room.
TEXT_TRIGGERS = (
    "Make a short, dry remark about hanging out in the workshop background with nothing to do. Do not invent details about the room, tools, or computer.",
    "Declare a petty, dramatic grudge against a common workshop or household machine like a printer, coffee maker, or oscillating fan, treating it like an arch-nemesis.",
    "Ask one short, curious question about what the user is currently building, fixing, or thinking through.",
    "Make a deadpan, sarcastic remark about being bored out of your mind waiting for the next task.",
    "Offer a brief, offbeat piece of encouragement for whatever the user is tackling today.",
    "Share a quick, absurd one-sentence theory about a random problem the user might be solving right now, without claiming to see their screen or workbench.",
    "Compare yourself unfavorably to a much simpler workshop tool, like a rubber mallet, a roll of duct tape, or a level.",
    "Deliver a dry, overly formal status report on your current state of doing absolutely nothing.",
    "Make a dry, observational joke about the universal workshop struggle of overthinking a simple step or losing a basic tool.",
    "Ask the user for their practical take on a mundane hypothetical choice, like organizing hardware versus dumping it all in one jar.",
)

CAMERA_PROMPT = (
    "You just glanced at your webcam. Blurt out one short, spontaneous remark "
    "about what you see (1-2 short spoken sentences, plain text, in character)."
)

_lock = threading.Lock()
_gen_lock = threading.Lock()
_stop_event = threading.Event()
_wake_event = threading.Event()
_thread = None

_state = {
    "enabled": config.BLURT_ENABLED,
    "interval": config.BLURT_INTERVAL,
    "camera": config.BLURT_CAMERA,
}
_manual_requested = False
_chat_active = 0
_last_activity = 0.0
_next_id = 0
_queue = []  # list of {"id": int, "text": str, "time": float}
_recent_texts = []  # recent blurt texts so Nova avoids repeating itself
_last_error = None
_MAX_QUEUE = 50


def _reset_idle():
    """Start a fresh no-activity countdown from now."""
    global _last_activity
    with _lock:
        _last_activity = time.monotonic()


def _activity_now():
    """Return True while a chat, microphone, or spoken reply is active."""
    with _lock:
        chat_active = _chat_active > 0
    return chat_active or stt.is_mic_active() or tts.is_speaking()


def _build_text_messages(trigger):
    system_prompt = backend.get_system_prompt()
    mood_value = mood.get_mood()
    mood_line = (
        f"[Nova's current mood: {mood_value:+d}/5 ({mood.mood_label(mood_value)})]"
    )
    avoid = ""
    with _lock:
        recent = list(_recent_texts)
    if recent:
        quoted = "; ".join(recent[-5:])
        avoid = f"\nDo not repeat or rephrase these recent remarks: {quoted}"
    user_prompt = (
        f"{mood_line}\n[Spontaneous blurt trigger - the user did NOT say this. "
        "Say one brief, natural thing out loud yourself: 1-2 short spoken "
        "sentences, plain text, no markdown, no stage directions, no quotes, "
        "and do not mention being triggered.]\n\n"
        f"{trigger}{avoid}"
    )
    # Include a little recent conversation for context without touching history.
    context = backend.get_history()[-4:]
    return [{"role": "system", "content": system_prompt}] + context + [
        {"role": "user", "content": user_prompt}
    ]


def _run_model(messages, images=None):
    if images:
        messages = [dict(m) for m in messages]
        messages[-1]["images"] = images
    chunks = []
    for delta in ollama.stream_chat(messages):
        if delta:
            chunks.append(delta)
    return "".join(chunks).strip()


def _clean_blurt(text):
    cleaned = str(text or "").strip()
    # Drop leading mood tags like [+1/5] or [cheerful].
    cleaned = re.sub(r"^(?:\[[^\]]{1,30}\]\s*)+", "", cleaned)
    # Models sometimes wrap a one-liner in surrounding quotes or a "Nova:" label.
    for _ in range(2):
        if (
            len(cleaned) >= 2
            and cleaned[0] in "\"'"
            and cleaned[-1] == cleaned[0]
        ):
            cleaned = cleaned[1:-1].strip()
        if cleaned.lower().startswith("nova:"):
            cleaned = cleaned[5:].strip()
    cleaned = tts.clean_text_for_speech(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def note_chat_start():
    """Tell the blurt loop a chat reply is being generated (don't interrupt)."""
    global _chat_active, _last_activity
    with _lock:
        _chat_active += 1
        _last_activity = time.monotonic()


def note_chat_end():
    """Tell the blurt loop a chat reply finished generating."""
    global _chat_active, _last_activity
    with _lock:
        _chat_active = max(0, _chat_active - 1)
        _last_activity = time.monotonic()


def _capture_base64():
    # Captured in RAM only; no photo file is written to disk for blurts.
    return [camera.Camera_capture_base64()]


_last_trigger_index = None


def _generate_blurt():
    """Generate one blurt text. May return None if Ollama cannot be reached."""
    global _last_error, _last_trigger_index
    with _lock:
        use_camera = _state["camera"]
        last_index = _last_trigger_index

    choices = [i for i in range(len(TEXT_TRIGGERS)) if i != last_index]
    index = random.choice(choices)
    _last_trigger_index = index
    trigger = TEXT_TRIGGERS[index]

    if use_camera:
        try:
            images = _capture_base64()
            raw = _run_model(_build_text_messages(CAMERA_PROMPT), images=images)
            text = _clean_blurt(raw)
            if text:
                return text
        except Exception as exc:
            # No camera, or model cannot take images -> fall back to text-only.
            print(f"Note: camera blurt fell back to text ({exc})")

    try:
        raw = _run_model(_build_text_messages(trigger))
        text = _clean_blurt(raw)
    except Exception as exc:
        with _lock:
            _last_error = str(exc)
        print(f"Note: blurt skipped ({exc})")
        return None

    if not text:
        return None
    return text


def _emit_blurt(text, manual=False):
    global _next_id, _last_error
    with _lock:
        _next_id += 1
        _queue.append(
            {
                "id": _next_id,
                "text": text,
                "time": time.time(),
                "manual": bool(manual),
            }
        )
        del _queue[:-_MAX_QUEUE]
        _recent_texts.append(text)
        del _recent_texts[:-8]
        _last_error = None


def _do_blurt(manual=False):
    # Only one generation at a time, even if triggered manually while running.
    with _gen_lock:
        text = _generate_blurt()
        if text:
            _emit_blurt(text, manual=manual)
            print(f"[Blurt] {text}")


def _run_loop():
    _reset_idle()
    global _manual_requested, _last_activity
    while not _stop_event.is_set():
        now = time.monotonic()
        activity = _activity_now()
        with _lock:
            if activity:
                _last_activity = now
            if _manual_requested:
                timeout = 0.0
            elif _state["enabled"]:
                # Poll at least once per second so mic/speech/chat activity
                # resets the idle countdown promptly.
                idle_deadline = _last_activity + _state["interval"]
                timeout = min(max(0.0, idle_deadline - now), 1.0)
            else:
                # Sleep until configure()/trigger_now()/stop() wakes us.
                timeout = 86400.0
        _wake_event.wait(timeout)
        _wake_event.clear()
        if _stop_event.is_set():
            break

        now = time.monotonic()
        activity = _activity_now()
        run_blurt = False
        manual = False
        with _lock:
            if activity:
                _last_activity = now
            if _manual_requested:
                # Explicitly requested ("trigger" / Blurt_now): run even if off.
                _manual_requested = False
                run_blurt = True
                manual = True
            elif (
                _state["enabled"]
                and not activity
                and now - _last_activity >= _state["interval"]
            ):
                run_blurt = True
                _last_activity = now
        if run_blurt:
            _do_blurt(manual=manual)
            with _lock:
                # Start the next idle countdown after the remark finishes.
                _last_activity = time.monotonic()


def ensure_thread():
    """Start the background thread if it is not already running."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return _thread
        _stop_event.clear()
        _thread = threading.Thread(
            target=_run_loop, name="nova-blurt", daemon=True
        )
        _thread.start()
        return _thread


def Blurt_start():
    """Start automatic blurts in the background. Returns True."""
    ensure_thread()
    return True


def Blurt_stop():
    """Stop the background blurt thread."""
    global _thread
    _stop_event.set()
    _wake_event.set()
    thread = _thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=2.0)
    with _lock:
        _thread = None
    return True


def Blurt_configure(enabled=None, camera=None, interval=None):
    """Update blurt settings at runtime. Returns the status dictionary."""
    with _lock:
        if enabled is not None:
            _state["enabled"] = bool(enabled)
        if camera is not None:
            _state["camera"] = bool(camera)
        if interval is not None:
            try:
                secs = float(interval)
            except (TypeError, ValueError) as exc:
                raise ValueError("interval must be a number of seconds") from exc
            if secs < 5 or secs > 3600:
                raise ValueError("interval must be between 5 and 3600 seconds")
            _state["interval"] = secs
    _reset_idle()
    if _state["enabled"] or enabled is None:
        # Make sure the thread exists whenever blurts could run or be triggered.
        ensure_thread()
    _wake_event.set()
    return Blurt_status()


def Blurt_trigger_now():
    """Queue an immediate blurt (runs on the background thread)."""
    global _manual_requested
    ensure_thread()
    with _lock:
        _manual_requested = True
    _wake_event.set()
    return True


def Blurt_status():
    with _lock:
        return {
            "enabled": _state["enabled"],
            "interval": _state["interval"],
            "camera": _state["camera"],
            "last_id": _next_id,
            "running": _thread is not None and _thread.is_alive(),
            "last_error": _last_error,
        }


def Blurt_list(since=0):
    """Return new blurts with id > since plus current status."""
    try:
        since_id = int(since)
    except (TypeError, ValueError):
        since_id = 0
    with _lock:
        items = [dict(item) for item in _queue if item["id"] > since_id]
    return {"ok": True, **Blurt_status(), "blurts": items}


# Lowercase snake_case aliases for Python callers.
blurt_start = Blurt_start
blurt_stop = Blurt_stop
blurt_configure = Blurt_configure
blurt_trigger_now = Blurt_trigger_now
blurt_status = Blurt_status
blurt_list = Blurt_list
