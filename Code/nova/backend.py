"""High-level Nova backend.

This module is the single place that connects chat state, memory, mood, and
Ollama. Future interfaces (web UI, cameras, Piper TTS, Whisper STT) can call
these functions instead of talking to the lower-level modules directly.
"""

import base64
import threading
from pathlib import Path

# A leading dot (`.`) means "import from the same nova package".
from . import camera, config, memory, mood, ollama

PROMPT_FILE = config.PROMPT_FILE

# Multiple web requests can call these functions at once. A lock makes sure
# only one thread reads/changes _state at a time, so the chat history cannot
# get scrambled or lost.
_lock = threading.Lock()
_state = {
    "system_prompt": config.DEFAULT_PROMPT,  # system instructions for the model
    "history": [],  # list of {"role": "user"/"assistant", "content": "..."}
    # Counts background memory jobs still running. The web page polls this so
    # it knows when new memories are ready to show.
    "pending_updates": 0,
}


def initialize():
    """Load the saved prompt, memories, and mood at startup."""
    load_system_prompt()
    memory_count = memory.load_memories()
    mood_value = mood.load_mood()
    return {"memories": memory_count, "mood": mood_value}


def load_system_prompt():
    """Read the prompt file into _state, or keep the default if it is missing."""
    try:
        text = PROMPT_FILE.read_text(encoding="utf-8").strip()
        if text:
            with _lock:
                _state["system_prompt"] = text
    except FileNotFoundError:
        # No prompt file yet is fine; config.DEFAULT_PROMPT is already loaded.
        pass


def save_system_prompt(text):
    """Write the prompt to disk so it is remembered after a restart."""
    # parents=True creates the prompts/ folder if it does not exist yet.
    PROMPT_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROMPT_FILE.write_text(text, encoding="utf-8")


def apply_system_prompt(text):
    """Save a new system prompt and start a fresh conversation."""
    with _lock:
        _state["system_prompt"] = text
        _state["history"] = []
    save_system_prompt(text)


def get_system_prompt():
    with _lock:
        return _state["system_prompt"]


def get_history():
    # Copy each message dict so callers cannot accidentally edit our live state.
    with _lock:
        return [dict(message) for message in _state["history"]]


def reset_history():
    with _lock:
        _state["history"] = []


def get_pending_updates():
    with _lock:
        return _state["pending_updates"]


def _increment_pending_updates():
    with _lock:
        _state["pending_updates"] += 1


def _decrement_pending_updates():
    with _lock:
        _state["pending_updates"] = max(0, _state["pending_updates"] - 1)


def get_state_payload():
    """Return all JSON data the web page needs when it first loads."""
    # Copy values out while holding the lock, then build the response after
    # releasing it. That keeps the lock held for as short a time as possible.
    with _lock:
        prompt = _state["system_prompt"]
        history = [dict(message) for message in _state["history"]]
        pending = _state["pending_updates"]
    mood_value = mood.get_mood()
    return {
        "model": config.MODEL,
        "decision_model": config.DECISION_MODEL,
        "system_prompt": prompt,
        "history": history,
        "mood": mood_value,
        "mood_label": mood.mood_label(mood_value),
        "mood_min": config.MOOD_MIN,
        "mood_max": config.MOOD_MAX,
        "pending_updates": pending,
    }


def get_mood_payload():
    return mood.mood_payload(pending=get_pending_updates())


def get_mood():
    return mood.get_mood()


def set_mood(value):
    return mood.set_mood(value)


def adjust_mood(delta):
    return mood.adjust_mood(delta)


def get_memories_payload():
    return {
        "memories": memory.list_memories(),
        "categories": memory.categories_payload(),
    }


def get_camera_payload():
    """Return camera status for the web page."""
    return {"ok": True, **camera.Camera_status()}


def _photo_result_payload(path):
    path = Path(path)
    return {
        "ok": True,
        "filename": path.name,
        "url": f"/captures/{path.name}",
        "path": str(path),
    }


def capture_camera_photo(index=None):
    """Capture a photo with the server's webcam (OpenCV) and save it."""
    path = camera.Camera_capture(index=index)
    return {**_photo_result_payload(path), "saved": True}


def capture_camera_image_base64(index=None):
    """Capture a photo in memory only (never written to disk) as base64."""
    b64 = camera.Camera_capture_base64(index=index)
    return {
        "ok": True,
        "saved": False,
        "image": b64,
        "data_url": f"data:image/jpeg;base64,{b64}",
        "mime": "image/jpeg",
    }


def save_camera_photo(data):
    """Save a base64 JPEG/PNG snapshot (for example from the browser camera)."""
    path = camera.Camera_save_data(data)
    return _photo_result_payload(path)


def get_blurts_payload(since=0):
    """Return blurts queued after `since` plus current blurt settings."""
    from . import blurt

    return blurt.Blurt_list(since=since)


def configure_blurt(data):
    """Apply blurt settings from a web/API dictionary, or trigger one now."""
    from . import blurt

    if data.get("trigger"):
        blurt.Blurt_trigger_now()
    return {
        "ok": True,
        **blurt.Blurt_configure(
            enabled=data.get("enabled"),
            camera=data.get("camera"),
            interval=data.get("interval"),
        ),
    }


def prepare_chat_images(images):
    """Validate and normalize an optional list of images for Ollama.

    Accepts base64 strings or `data:image/...;base64,...` URLs and returns
    plain base64 strings. Caps count and total size to keep requests bounded.
    """
    if not images:
        return []
    if not isinstance(images, list):
        raise ValueError("images must be a list of base64 strings")
    if len(images) > 4:
        raise ValueError("At most 4 images can be sent at once")

    prepared = []
    for item in images:
        raw = camera.decode_base64_image(item)
        camera.image_extension(raw)  # ensures JPEG or PNG
        prepared.append(base64.b64encode(raw).decode("ascii"))
    return prepared


def add_memory(text, category=None):
    category = memory.normalize_category(category)
    if category is None:
        category = memory.classify_memory_category(text)
    added = memory.add_memory(text, category)
    return {
        "ok": True,
        "added": added,
        "category": category,
        "memories": memory.list_memories(),
    }


def delete_memory(text):
    removed = memory.delete_memory(text) if text else False
    return {
        "ok": True,
        "removed": removed,
        "memories": memory.list_memories(),
    }


def recent_history(limit=4):
    # Negative slicing ([-limit:]) returns the last `limit` items.
    with _lock:
        return [dict(message) for message in _state["history"][-limit:]]


def record_turn(user_text, assistant_text):
    """Remember one user message and Nova's reply for future context."""
    with _lock:
        _state["history"].append({"role": "user", "content": user_text})
        _state["history"].append({"role": "assistant", "content": assistant_text})
        # Keep only the newest MAX_HISTORY messages so the prompt stays small.
        _state["history"] = _state["history"][-config.MAX_HISTORY :]


def build_messages_with(extra):
    """Build the full message list sent to Ollama.

    Ollama expects a list of role/content dictionaries: the system prompt
    first, then earlier conversation messages, then the new user message.
    """
    with _lock:
        return (
            [{"role": "system", "content": _state["system_prompt"]}]
            + list(_state["history"][-config.MAX_HISTORY :])
            + [extra]
        )


def compose_user_message(text):
    """Attach relevant saved memories and current mood to a user message."""
    with _lock:
        recent = [
            message["content"]
            for message in _state["history"][-6:]
            if message["role"] == "user"
        ]
    memories = memory.relevant_memories("\n".join(recent + [text]))
    mood_value = mood.get_mood()
    mood_line = (
        f"[Nova's current mood: {mood_value:+d}/5 ({mood.mood_label(mood_value)})]"
    )
    prefix = ""
    if memories:
        lines = "\n".join(
            f"- [{config.MEMORY_CATEGORY_LABELS.get(m['category'], m['category'])}] "
            f"{m['text']}"
            for m in memories
        )
        if memory.is_recall_query(text):
            header = (
                "Saved memories are written from Nova's perspective: 'I/my' "
                "means Nova, and 'the user' means the user. The user is asking "
                "what you remember; answer from these facts, or say if none match:"
            )
        else:
            header = (
                "Saved memories use Nova's perspective: 'I/my' means Nova, "
                "and 'the user' means the user. Use naturally when relevant:"
            )
        prefix = f"[{header}\n{lines}]\n"
    return f"{prefix}{mood_line}\n\n{text}"


def _run_turn_updates(user_text, recent_messages, tagged_facts):
    """Background job: decide and save memories after a reply is finished."""
    try:
        memory.process_turn_memories(user_text, recent_messages, tagged_facts)
    finally:
        # finally always runs, even if saving memories fails, so the
        # pending counter never gets stuck above zero.
        _decrement_pending_updates()


def _run_mood_update(user_text):
    """Background job: let the decision model judge subtle mood changes."""
    try:
        delta = mood.classify_mood_delta(user_text)
        if delta:
            mood.adjust_mood(delta)
    except Exception as exc:
        print(f"Warning: mood update failed: {exc}")
    finally:
        _decrement_pending_updates()


def stream_chat_response(user_text, images=None):
    """Yield stream events for one user chat turn.

    This is a generator: `yield` sends a small piece of data back to the
    caller immediately, then pauses until the caller asks for the next piece.

    Args:
        user_text: The user's message text.
        images: Optional list of base64 JPEG/PNG images to attach.

    Events are dictionaries:
        {"delta": "..."}  for streamed reply text
        {"error": "..."}  if Ollama could not be reached
        {"done": True}    when the turn is complete
    """
    text = str(user_text).strip()
    try:
        image_list = prepare_chat_images(images)
    except (ValueError, RuntimeError) as exc:
        yield {"error": f"Invalid image attachment: {exc}"}
        return
    if not text and image_list:
        text = "What do you see in this photo?"
    if not text:
        yield {"error": "Empty message"}
        return

    # Update mood and save clear facts right away, before asking the model.
    # This keeps them instant and independent of the chat reply.
    mood_delta = mood.heuristic_mood_delta(text)
    if mood_delta:
        mood.adjust_mood(mood_delta)
    memory.save_heuristic_memory(text)

    # Snapshot recent messages before this turn is added, so the background
    # memory job can use the conversation as context.
    recent_context = recent_history()
    user_message = {"role": "user", "content": compose_user_message(text)}
    if image_list:
        # Ollama's chat API accepts a list of base64 strings in `images`.
        # Only attach them to this turn's message (history stays text-only).
        user_message["images"] = image_list
    messages = build_messages_with(user_message)
    from . import blurt

    blurt.note_chat_start()
    full = []  # collected reply pieces, joined at the end for history
    pending = ""  # partial "[REMEMBER: ..." tag kept between chunks
    tagged_facts = []  # facts Nova wrote in [REMEMBER: ...] tags
    try:
        for delta in ollama.stream_chat(messages):
            # Replies can contain hidden [REMEMBER: ...] tags. filter_reply_chunk
            # removes them and returns only safe text to show the user.
            pending, safe = memory.filter_reply_chunk(
                pending, delta, on_fact=tagged_facts.append
            )
            if safe:
                full.append(safe)
                yield {"delta": safe}
        # flush=True handles a tag at the very end of the stream.
        pending, safe = memory.filter_reply_chunk(
            pending, "", flush=True, on_fact=tagged_facts.append
        )
        if safe:
            full.append(safe)
            yield {"delta": safe}
    except Exception as exc:
        if image_list:
            yield {
                "error": (
                    f"Couldn't process image with Ollama: {exc}. "
                    "Make sure NOVA_MODEL supports vision/image input."
                )
            }
        else:
            yield {"error": f"Couldn't reach Ollama: {exc}"}
        return
    finally:
        blurt.note_chat_end()

    reply = "".join(full)
    record_turn(text, reply)
    _increment_pending_updates()
    # Save memories in a background thread so the reply finishes immediately.
    # daemon=True means this thread will not stop Python from exiting.
    threading.Thread(
        target=_run_turn_updates,
        args=(text, recent_context, tagged_facts),
        daemon=True,
    ).start()
    # If the fast keyword check did not detect any sentiment, ask the small
    # decision model in the background so natural praise/insults still move
    # the mood. The web UI polls while pending_updates > 0.
    if not mood_delta:
        _increment_pending_updates()
        threading.Thread(
            target=_run_mood_update,
            args=(text,),
            daemon=True,
        ).start()
    yield {"done": True}


def get_reply(user_text, images=None):
    """Return the full reply text for one turn (for voice/TTS or other clients).

    The web UI uses stream_chat_response() so text appears as it is generated.
    Voice modules and simple scripts can use this helper when they just want
    the finished reply as one string.
    """
    parts = []
    for event in stream_chat_response(user_text, images=images):
        if "delta" in event:
            parts.append(event["delta"])
        elif "error" in event:
            raise RuntimeError(event["error"])
    return "".join(parts)
