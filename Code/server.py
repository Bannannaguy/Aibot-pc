"""Nova server: one easy place to find all the main functions.

This file is like an Arduino library's main header: you import `server` and
call simple functions to talk to Ollama, use memories, use mood, take photos
(Camera, in RAM by default), use spontaneous remarks (Blurt), and use
speech-to-text (Whisper) or text-to-speech (Piper).

Run the web server (Windows PowerShell):
    .\.venv\Scripts\python.exe Code\server.py

Or use it from another Python file (Arduino-style function names):
    import sys
    sys.path.insert(0, "Code")
    import server

    server.Ollama_start()
    reply = server.Ollama_chat("Hello Nova")
    server.Piper_speak(reply)
    server.Piper_stop_speaking()                     # cut off speech anytime

    path = server.Whisper_record(seconds=5)       # fixed 5s mic recording -> WAV
    text = server.Whisper_transcribe(path)        # speech to text
    heard = server.Whisper_listen()              # voice-activated mic -> text
    photo_b64 = server.Camera_capture_base64()   # webcam photo in RAM (no file)

The short names (chat, speak, listen) also still work.
"""

import sys
import threading
from pathlib import Path

# Running `python Code/server.py` puts Code/ on Python's import path, but
# adding it here too lets other scripts import this file from any folder.
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

# These are the lower-level parts of Nova. The functions below wrap them in
# simpler names and keep the details in one place.
from nova import (  # noqa: E402
    backend,
    blurt,
    camera,
    config,
    html_server,
    memory,
    modules,
    mood,
    ollama,
    stt,
    tts,
)

# Make sure the saved prompt, memories, and mood are loaded only once, even if
# functions are called from several threads.
_init_lock = threading.Lock()
_initialized = False

# Set when the web page's MIC button is pressed (handled by /api/voice/listen).
_mic_lock = threading.Lock()
_mic_pressed = False


def initialize():
    """Load saved prompt, memories, and mood from disk (only once).

    Returns a small summary dictionary like:
        {"memories": 3, "mood": 0}
    """
    global _initialized
    with _init_lock:
        if not _initialized:
            summary = backend.initialize()
            _initialized = True
            return summary
        # Already loaded: report the current numbers without reloading files.
        return {
            "memories": len(memory.list_memories()),
            "mood": mood.get_mood(),
        }


# ---- Chat / Ollama ---------------------------------------------------------
def chat(message, images=None):
    """Send one message to Ollama and return Nova's full reply as text.

    This also updates mood and saves memories, just like the web page does.
    Pass `images` (a list of base64 JPEG/PNG strings) to ask about pictures.

    Example:
        reply = server.chat("What tools do you like?")
    """
    initialize()
    # backend.get_reply() collects all streamed chunks into one string.
    return backend.get_reply(message, images=images)


def chat_with_ollama(message, images=None):
    """Same as chat(). Kept as a more descriptive name."""
    return chat(message, images=images)


def stream_chat(message, images=None):
    """Send a message and yield reply text pieces as Ollama writes them.

    Use this when you want live text (for example, a voice module that starts
    speaking sentence by sentence):

        for piece in server.stream_chat("Tell me a joke"):
            print(piece, end="", flush=True)
    """
    initialize()
    for event in backend.stream_chat_response(message, images=images):
        if "delta" in event:
            yield event["delta"]
        elif "error" in event:
            raise RuntimeError(event["error"])


def stream_chat_with_ollama(message):
    """Same as stream_chat(). More descriptive alias."""
    yield from stream_chat(message)


def reset_chat():
    """Forget the current conversation history (prompt/memories stay)."""
    initialize()
    backend.reset_history()


def get_history():
    """Return the conversation history as a list of role/content dictionaries."""
    initialize()
    return backend.get_history()


# ---- Memories --------------------------------------------------------------
def get_memories():
    """Return all saved memories as a list of dictionaries."""
    initialize()
    return memory.list_memories()


def remember(text, category=None):
    """Save a memory.

    Args:
        text: The fact to remember.
        category: Optional one of "short_term", "personal", "preferences",
                  "routine", "general". If omitted it is auto-classified.

    Returns:
        True if a new memory was saved, False if it was empty or a duplicate.
    """
    initialize()
    result = backend.add_memory(text, category)
    return result["added"]


def forget(text):
    """Delete a memory that matches `text`. Returns True if one was removed."""
    initialize()
    result = backend.delete_memory(text)
    return result["removed"]


def find_memories(query, limit=6):
    """Search saved memories matching `query` (fuzzy word and synonym aware).

    Unlike chat recall, this only returns memories that actually match `query`
    and does not pad with unrelated recent memories.
    """
    initialize()
    return memory.relevant_memories(query, limit=limit, include_recent=False)


# ---- Mood ------------------------------------------------------------------
def get_mood():
    """Return Nova's current mood from -5 (mad) to +5 (happy)."""
    initialize()
    return mood.get_mood()


def set_mood(value):
    """Set Nova's mood to a number from -5 to +5 and save it to disk."""
    initialize()
    return mood.set_mood(value)


def change_mood(delta):
    """Nudge Nova's mood by delta (-2 to +2) and save it to disk."""
    initialize()
    return mood.adjust_mood(delta)


# ---- Prompt / state --------------------------------------------------------
def get_system_prompt():
    """Return the current system prompt text."""
    initialize()
    return backend.get_system_prompt()


def set_system_prompt(text):
    """Save a new system prompt and start a fresh conversation."""
    initialize()
    backend.apply_system_prompt(str(text).strip())


def get_state():
    """Return all state the web page needs (model, prompt, history, mood)."""
    initialize()
    return backend.get_state_payload()


# ---- Microphone button -----------------------------------------------------
def _Mic_mark_pressed():
    """Remember that the MIC button was pressed."""
    global _mic_pressed
    with _mic_lock:
        _mic_pressed = True


def Mic_pressed():
    """Return True once if the MIC button was pressed, then reset."""
    global _mic_pressed
    with _mic_lock:
        if not _mic_pressed:
            return False
        _mic_pressed = False
        return True


mic_pressed = Mic_pressed


# ---- Text-to-speech (Piper) ------------------------------------------------
def speak(text, output_path=None, play=True):
    """Say text out loud using Piper TTS.

    Args:
        text: Words to speak.
        output_path: Optional path to save the WAV file instead of deleting it.
        play: Set False to only save the WAV file and not play it.

    Example:
        server.speak("Hello, I am Nova.")
    """
    return tts.speak(text, output_path=output_path, play=play)


def synthesize_to_wav(text, output_path):
    """Create a WAV audio file from text without playing it."""
    return tts.synthesize_to_wav(text, output_path)


def play_wav(path):
    """Play an existing WAV file through the speakers."""
    return tts.play_wav(path)


# ---- Speech-to-text (Whisper) ----------------------------------------------
def listen(audio_path=None, seconds=5):
    """Turn speech into text.

    If audio_path is given, transcribe that audio file.
    If audio_path is None, record from the microphone with voice-activity
    detection (starts on speech, stops after a pause, up to ~20s) and
    transcribe the recording. The temporary WAV is deleted afterwards.

    Example:
        text = server.listen("voice_note.wav")
        text = server.listen()             # voice-activated mic capture
    """
    return stt.listen(audio_path=audio_path, seconds=seconds)


def transcribe(audio_path):
    """Transcribe an existing audio file to text with Whisper."""
    return stt.transcribe(audio_path)


def record_audio(output_path, seconds=5, device=None, vad=False):
    """Record from the microphone to a 16 kHz WAV file (Windows waveIn)."""
    return stt.record_audio(output_path, seconds=seconds, device=device, vad=vad)


def listen_and_reply(audio_path=None, seconds=5, talk_back=True):
    """Full voice turn: hear speech, ask Nova, optionally speak the reply.

    Returns:
        (user_text, reply_text)

    Example:
        heard, reply = server.listen_and_reply("question.wav")
    """
    user_text = listen(audio_path=audio_path, seconds=seconds)
    if not user_text:
        return "", ""
    reply = chat(user_text)
    if talk_back:
        speak(reply)
    return user_text, reply


# Friendly alias: some people think of this as a voice chat function.
voice_chat = listen_and_reply


# ---- Named hardware/AI functions (Arduino-style) ---------------------------
# These names say which program they belong to:
#   Ollama_*  -> Ollama AI model
#   Whisper_* -> Whisper speech-to-text
#   Piper_*   -> Piper text-to-speech
# The real code and comments are in nova/ollama.py, nova/stt.py, nova/tts.py.

def Ollama_start(wait_seconds=15):
    """Start Ollama if needed and load the chat model. Returns True/False.

    Example:
        if server.Ollama_start():
            print("Ollama is ready")
    """
    return ollama.Ollama_start(wait_seconds=wait_seconds)


def Ollama_chat(message, images=None):
    """Send a message to Ollama through Nova and return the reply text.

    Same as chat(), but the name makes it clear which AI does the talking.
    `images` is an optional list of base64 JPEG/PNG strings (vision models).
    """
    return chat(message, images=images)


def Ollama_stream(message, images=None):
    """Yield reply text pieces from Ollama as they are written."""
    yield from stream_chat(message, images=images)


def Ollama_stop():
    """Unload Nova's Ollama models from memory (Ollama keeps running)."""
    return ollama.Ollama_stop()


def Whisper_start():
    """Load the Whisper speech-to-text model now. Returns True when ready."""
    return stt.Whisper_start()


def Whisper_record(output_path=None, seconds=5, device=None, vad=False):
    """Record from the microphone and return the WAV file path (16 kHz mono).

    With no output_path it saves to Code/recordings/recording.wav.
    Pass device=index or a name substring to pick a specific microphone.
    """
    return stt.Whisper_record(
        output_path=output_path, seconds=seconds, device=device, vad=vad
    )


def Whisper_transcribe(audio_path, language=None):
    """Turn an audio file into text using Whisper."""
    return stt.Whisper_transcribe(audio_path, language=language)


def Whisper_listen(
    audio_path=None,
    seconds=5,
    device=None,
    vad=True,
    max_seconds=None,
    silence_seconds=None,
    start_timeout=None,
):
    """Record from the mic (or transcribe a file) and return recognized text.

    With vad=True (default), recording starts on your voice and stops
    automatically after a short silence. Pass vad=False to record exactly
    `seconds` seconds.
    """
    return stt.Whisper_listen(
        audio_path=audio_path,
        seconds=seconds,
        device=device,
        vad=vad,
        max_seconds=max_seconds,
        silence_seconds=silence_seconds,
        start_timeout=start_timeout,
    )


def Whisper_list_microphones():
    """Return a list of available Windows microphones."""
    return stt.Whisper_list_microphones()


def Whisper_mic_status():
    """Return microphone devices, busy state, and Whisper settings."""
    return stt.Whisper_mic_status()


def Whisper_set_mic_device(device=None):
    """Set the PC microphone used by server recordings (index, name, or None)."""
    return stt.Whisper_set_mic_device(device)


def Whisper_cancel_recording():
    """Cancel a server-side microphone recording currently in progress."""
    return stt.Whisper_cancel_recording()


def Piper_start():
    """Load the Piper text-to-speech voice now. Returns True when ready."""
    return tts.Piper_start()


def Piper_speak(text, output_path=None, play=True):
    """Say text out loud using Piper text-to-speech."""
    return tts.Piper_speak(text, output_path=output_path, play=play)


def Piper_save(text, output_path="speech.wav"):
    """Save spoken text to a WAV file without playing it."""
    return tts.Piper_save(text, output_path=output_path)


def Piper_play(path):
    """Play an existing WAV file through the speakers."""
    return tts.Piper_play(path)


def Piper_stop_speaking():
    """Stop Piper audio immediately and cancel any queued speech."""
    return tts.Piper_stop_speaking()


# ---- Camera (webcam) -------------------------------------------------------
def Camera_start(index=None):
    """Open the webcam now (OpenCV) and keep it ready. Returns True/False."""
    return camera.Camera_start(index=index)


def Camera_capture(output_path=None, index=None):
    """Take one photo from the webcam and save it, returning the Path.

    With no output_path it saves to Code/captures/capture-<timestamp>.jpg,
    which is auto-deleted after NOVA_CAPTURE_MAX_AGE (default 1 hour) or once
    more than NOVA_CAPTURE_KEEP (default 20) saved photos exist.
    """
    return camera.Camera_capture(output_path=output_path, index=index)


def Camera_capture_base64(index=None):
    """Take one photo in memory (base64 JPEG) without writing any file to disk."""
    return camera.Camera_capture_base64(index=index)


def Camera_cleanup():
    """Delete expired/excess `capture-*` photos in Code/captures/ now."""
    return camera.Camera_cleanup()


def Camera_stop():
    """Release the webcam so other programs can use it."""
    return camera.Camera_stop()


def Camera_status():
    """Return a dictionary with camera status (index, opened, opencv_installed)."""
    return camera.Camera_status()


# ---- Blurts (spontaneous remarks) ------------------------------------------
def Blurt_start(enabled=True):
    """Start spontaneous blurts in the background (default every 3 minutes)."""
    blurt.Blurt_configure(enabled=enabled)
    return blurt.Blurt_start()


def Blurt_stop():
    """Stop the background blurt thread."""
    return blurt.Blurt_stop()


def Blurt_now():
    """Trigger an immediate spontaneous blurt in the background."""
    return blurt.Blurt_trigger_now()


def Blurt_configure(enabled=None, camera=None, interval=None):
    """Change blurt settings. interval is seconds (5-3600, default 180)."""
    return blurt.Blurt_configure(enabled=enabled, camera=camera, interval=interval)


def Blurt_status():
    """Return current blurt settings and state."""
    return blurt.Blurt_status()


# Lowercase aliases in case you prefer Python snake_case names.
ollama_start = Ollama_start
ollama_chat = Ollama_chat
ollama_stream = Ollama_stream
ollama_stop = Ollama_stop
whisper_start = Whisper_start
whisper_record = Whisper_record
whisper_transcribe = Whisper_transcribe
whisper_listen = Whisper_listen
whisper_list_microphones = Whisper_list_microphones
whisper_mic_status = Whisper_mic_status
whisper_set_mic_device = Whisper_set_mic_device
whisper_cancel_recording = Whisper_cancel_recording
piper_start = Piper_start
piper_speak = Piper_speak
piper_save = Piper_save
piper_play = Piper_play
piper_stop_speaking = Piper_stop_speaking
camera_start = Camera_start
camera_capture = Camera_capture
camera_capture_base64 = Camera_capture_base64
camera_cleanup = Camera_cleanup
camera_stop = Camera_stop
camera_status = Camera_status
blurt_start = Blurt_start
blurt_stop = Blurt_stop
blurt_now = Blurt_now
blurt_configure = Blurt_configure
blurt_status = Blurt_status


# ---- Modules ---------------------------------------------------------------
def Module_start(module):
    """Set up and start one module declared in main.py (e.g. camera.MODULE)."""
    return modules.start_module(module, backend)


def Module_stop(module):
    """Stop one module declared in main.py."""
    return modules.stop_module(module)


def Modules_list():
    """Return status dictionaries for all declared/started modules."""
    return modules.list_modules()


# ---- Web server ------------------------------------------------------------
def Server_start():
    """Prepare Nova for the web interface and return the server object.

    Loads saved state and creates the HTTP server. Call Ollama_start() to load
    the chat model and Module_start() for each module declared in main.py.
    """
    summary = initialize()
    web_server = html_server.create_server()
    print(f"NOVA web interface running at http://{config.HOST}:{config.PORT}")
    print(
        f"Model: {config.MODEL}  Decision model: {config.DECISION_MODEL}  "
        f"({summary['memories']} memories loaded, mood {summary['mood']:+d}, "
        "Ctrl+C to stop)"
    )
    return web_server


def Server_serve(web_server):
    """Run the main web request loop until interrupted."""
    web_server.serve_forever()


def Server_stop(web_server):
    """Close the web server."""
    web_server.server_close()


def run():
    """Start the Nova web interface and keep it running until Ctrl+C.

    The main program loop itself lives in `main.py`. This helper imports it
    here (inside the function) so `import server` does not create a circular
    import.
    """
    from main import main as start_main

    return start_main()


# Lowercase aliases for people who prefer Python snake_case names.
module_start = Module_start
module_stop = Module_stop
modules_list = Modules_list
server_start = Server_start
server_serve = Server_serve
server_stop = Server_stop

# Keep `main` as an alias in case older scripts called server.main().
main = run


# This check is true only when run directly, not when imported as a library.
if __name__ == "__main__":
    run()
