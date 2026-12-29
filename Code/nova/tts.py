"""Text-to-speech (TTS) using Piper.

TTS means "Text To Speech": it turns written words into spoken audio.
This module uses the Piper Python package and a voice model file (for example
`voices/glados/glados_piper_medium.onnx`) to create a WAV sound file, then
plays it through speakers using Win32 waveOut (`winmm.dll`).

Easy functions in this file:
    Piper_start()                       -> load the Piper voice model
    Piper_speak("Hello")                -> create audio and play it out loud
    Piper_save(text, path)              -> save spoken audio to a .wav file
    Piper_play(path)                    -> play an existing .wav file
    Piper_stop_speaking()               -> stop playback and cancel queued speech

The voice model is loaded only the first time it is needed, because loading it
takes a moment and uses memory.
"""

import io
import os
import re
import tempfile
import threading
import time
import wave
from pathlib import Path

from . import config

# Only one voice object should be created even if two threads ask at once.
_lock = threading.Lock()
_voice = None  # filled in by load_voice(), kept loaded for faster speech
# Serialize spoken playback so two threads never talk over each other, and
# track a stop generation so cancelled/queued speech never plays after a stop.
_speak_lock = threading.Lock()
_gen_lock = threading.Lock()
_stop_generation = 0
_active_waveout = None  # HWAVEOUT handle currently playing (guarded by _gen_lock)


def _get_stop_generation():
    with _gen_lock:
        return _stop_generation


def stop_speaking():
    """Immediately stop any Piper playback in progress and cancel queued speech.

    Useful when the user presses the microphone button so Nova does not talk
    over (or get recorded by) their voice.
    """
    global _stop_generation
    with _gen_lock:
        _stop_generation += 1
        handle = _active_waveout
        if handle:
            # waveOutReset cuts off playback from any thread in ~10 ms.
            # (winsound.PlaySound(None, 0) blocks for seconds behind other
            # playback threads on this Windows audio stack.)
            import ctypes

            try:
                ctypes.windll.winmm.waveOutReset(ctypes.c_void_p(handle))
            except Exception:
                pass
    return True


def is_speaking():
    """Return True while Piper audio is actively playing through speakers."""
    return _speak_lock.locked()


def load_voice():
    """Load the Piper voice model once and reuse it.

    Returns the PiperVoice object. Raises RuntimeError with a helpful message
    if Piper or the voice file is missing.
    """
    global _voice
    # Double-checked locking: check first (fast), then lock and check again in
    # case another thread loaded the voice while we were waiting.
    if _voice is None:
        with _lock:
            if _voice is None:
                try:
                    # piper-tts 1.9+ uses the package name "piper_tts".
                    # Older installs used "piper", so fall back to that.
                    try:
                        from piper_tts import PiperVoice
                    except ImportError:
                        from piper import PiperVoice
                except ImportError as exc:
                    raise RuntimeError(
                        "Piper TTS is not installed. Install it with: "
                        "python -m pip install piper-tts"
                    ) from exc

                voice_path = Path(config.VOICE_FILE)
                if not voice_path.is_file():
                    raise RuntimeError(
                        f"Piper voice file not found: {voice_path}. "
                        "Set NOVA_VOICE to your .onnx voice file."
                    )

                print(f"Loading Piper voice: {voice_path.name}")
                # PiperVoice.load() reads the .onnx model and its .onnx.json
                # config file (Piper finds the .json next to the .onnx).
                _voice = PiperVoice.load(str(voice_path))
    return _voice


def clean_text_for_speech(text):
    """Remove mood tags and markdown symbols Piper would pronounce weirdly."""
    cleaned = str(text)
    # Mood prefixes like [0/5], [+2/5], or [-1/5], and Nova's mood labels.
    cleaned = re.sub(r"\[\s*[+-]?\d+\s*/\s*\d+\s*\]", " ", cleaned)
    cleaned = re.sub(r"\[[^\]]*mood[^\]]*\]", " ", cleaned, flags=re.IGNORECASE)
    # Markdown formatting characters are not speech.
    cleaned = re.sub(r"[*_#`~]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def synthesize_to_wav(text, output_path):
    """Turn text into spoken audio and save it as a WAV file.

    Args:
        text: What to say.
        output_path: Where to save the .wav file (str or Path).

    Returns:
        Path to the saved WAV file, or None if text was empty.
    """
    text = clean_text_for_speech(text)
    if not text:
        return None

    voice = load_voice()
    output_path = Path(output_path)
    # Create the parent folder if it does not exist yet.
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # wave.open(..., "wb") opens a file for writing a WAV. Piper writes the
    # correct sample rate, channels, and audio frames into it.
    with wave.open(str(output_path), "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    return output_path


def synthesize_to_bytes(text):
    """Turn text into spoken audio and return the WAV bytes in memory.

    Useful if you want to send audio over a network or save it yourself.
    Returns b"" if text is empty.
    """
    text = clean_text_for_speech(text)
    if not text:
        return b""

    voice = load_voice()
    # BytesIO is a file-like object that stores bytes in RAM instead of disk.
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    return buffer.getvalue()


def _waveout_api():
    """Set up ctypes signatures for Win32 waveOut playback functions."""
    import ctypes
    import ctypes.wintypes as wt

    winmm = ctypes.windll.winmm

    class WaveFormat(ctypes.Structure):
        _fields_ = [
            ("wFormatTag", wt.WORD),
            ("nChannels", wt.WORD),
            ("nSamplesPerSec", wt.DWORD),
            ("nAvgBytesPerSec", wt.DWORD),
            ("nBlockAlign", wt.WORD),
            ("wBitsPerSample", wt.WORD),
            ("cbSize", wt.WORD),
        ]

    class WaveHdr(ctypes.Structure):
        _fields_ = [
            ("lpData", ctypes.c_void_p),
            ("dwBufferLength", wt.DWORD),
            ("dwBytesRecorded", wt.DWORD),
            ("dwUser", ctypes.c_void_p),
            ("dwFlags", wt.DWORD),
            ("dwLoops", wt.DWORD),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_void_p),
        ]

    winmm.waveOutOpen.argtypes = [
        ctypes.POINTER(wt.HANDLE),
        wt.UINT,
        ctypes.POINTER(WaveFormat),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
    ]
    winmm.waveOutPrepareHeader.argtypes = [
        wt.HANDLE, ctypes.POINTER(WaveHdr), wt.UINT
    ]
    winmm.waveOutWrite.argtypes = [
        wt.HANDLE, ctypes.POINTER(WaveHdr), wt.UINT
    ]
    winmm.waveOutReset.argtypes = [wt.HANDLE]
    winmm.waveOutUnprepareHeader.argtypes = [
        wt.HANDLE, ctypes.POINTER(WaveHdr), wt.UINT
    ]
    winmm.waveOutClose.argtypes = [wt.HANDLE]
    for fn in (
        winmm.waveOutOpen,
        winmm.waveOutPrepareHeader,
        winmm.waveOutWrite,
        winmm.waveOutReset,
        winmm.waveOutUnprepareHeader,
        winmm.waveOutClose,
    ):
        fn.restype = ctypes.c_uint
    return winmm, WaveFormat, WaveHdr


def play_wav(path, gen=None):
    """Play a WAV file through the speakers and wait until it finishes.

    Uses Win32 waveOut* (handle-based, non-blocking) instead of
    `winsound.PlaySound` or MCI:
      - `waveOutWrite` queues PCM asynchronously and `WHDR_DONE` tells us
        exactly when audio finishes playing.
      - `waveOutReset(hwo)` from `stop_speaking()` silences audio in ~10 ms
        from any thread (winsound/MCI block for seconds or deadlock).
      - A bounded wait (duration + 6s grace) guarantees a reply can never hang
        forever if Windows has no working speakers consuming audio.

    Pass `gen` (the stop generation captured before speaking) to stop early
    when speech is cancelled. Returns True if playback completed or ran.
    """
    import ctypes
    import ctypes.wintypes as wt

    global _active_waveout

    try:
        winmm, WaveFormat, WaveHdr = _waveout_api()
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            rate = wf.getframerate()
            width = wf.getsampwidth()
            frames = wf.getnframes()
            pcm = wf.readframes(frames)
        duration = frames / float(rate or 16000)
        fmt = WaveFormat(
            1, channels, rate, rate * channels * width,
            channels * width, width * 8, 0,
        )
    except Exception as exc:
        print(f"Warning: could not read WAV for playback: {exc}")
        return False

    hwo = wt.HANDLE()
    err = winmm.waveOutOpen(
        ctypes.byref(hwo), 0xFFFFFFFF, ctypes.byref(fmt), None, None, 0
    )
    if err != 0:
        print(
            f"Warning: no audio output device available (waveOutOpen error {err}). "
            "Check Windows Sound > Output (connect/unmute speakers or headphones)."
        )
        return False

    handle_val = int(hwo.value or 0)
    with _gen_lock:
        _active_waveout = handle_val

    buf = None
    hdr = None
    try:
        buf = (ctypes.c_ubyte * len(pcm)).from_buffer_copy(pcm)
        hdr = WaveHdr(
            ctypes.cast(buf, ctypes.c_void_p), len(pcm), 0, None, 0, 0, None, None
        )
        hdr_size = ctypes.sizeof(WaveHdr)
        err = winmm.waveOutPrepareHeader(hwo, ctypes.byref(hdr), hdr_size)
        if err != 0:
            return False
        err = winmm.waveOutWrite(hwo, ctypes.byref(hdr), hdr_size)
        if err != 0:
            return False

        WHDR_DONE = 0x00010000
        deadline = time.monotonic() + duration + 6.0
        while True:
            if gen is not None and gen != _get_stop_generation():
                break
            if hdr.dwFlags & WHDR_DONE:
                break
            if time.monotonic() >= deadline:
                # Windows never consumed the audio (stalled/disconnected
                # endpoint or muted driver). Move on instead of hanging.
                print(
                    "Warning: speaker playback timed out. Check Windows "
                    "Sound > Output device and speaker volume/mute."
                )
                break
            time.sleep(0.03)
        return True
    finally:
        with _gen_lock:
            if _active_waveout == handle_val:
                _active_waveout = None
        # Reset returns queued buffers so unprepare/close never block or leak.
        winmm.waveOutReset(hwo)
        if hdr is not None:
            try:
                winmm.waveOutUnprepareHeader(
                    hwo, ctypes.byref(hdr), ctypes.sizeof(WaveHdr)
                )
            except Exception:
                pass
        winmm.waveOutClose(hwo)


def speak(text, output_path=None, play=True):
    """Speak text out loud with Piper.

    Args:
        text: Words to say.
        output_path: Optional path to keep the generated WAV file.
        play: Set False to only generate the file without playing it.

    Returns:
        Path to the saved WAV file when `output_path` was given (even with
        `play=False` or if queued playback was cancelled), otherwise None
        (temporary playback files are deleted after playback). Also returns
        None if text was empty or speech was cancelled while waiting to speak.
    """
    text = clean_text_for_speech(text)
    if not text:
        return None

    gen = _get_stop_generation()
    with _speak_lock:
        # A stop_speaking() call while this request waited in line means the
        # user cancelled speech (for example pressed MIC) - do not play now.
        if gen != _get_stop_generation():
            return None

        if output_path is not None:
            # Caller wants to keep the file.
            path = synthesize_to_wav(text, output_path)
            if play and gen == _get_stop_generation():
                play_wav(path, gen=gen)
            return path

        # No output path: use a temporary file, play it, then delete it so audio
        # files do not pile up on disk.
        # delete=False is needed because Windows cannot open an already-open temp
        # file by name; we delete it ourselves in finally.
        temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        temp_path = temp.name
        temp.close()
        try:
            synthesize_to_wav(text, temp_path)
            if play and gen == _get_stop_generation():
                play_wav(temp_path, gen=gen)
        finally:
            # finally always runs, even if synthesis/playback failed.
            try:
                os.remove(temp_path)
            except OSError:
                pass
    return None


# ---- Simple Arduino-style named functions ----------------------------------
def Piper_start():
    """Load the Piper voice model into memory now instead of on first use.

    Call this once at the start of a voice script if you want the first
    sentence to be fast:

        import server
        server.Piper_start()

    Returns True when the voice is ready.
    """
    load_voice()
    return True


def Piper_speak(text, output_path=None, play=True):
    """Say text out loud with Piper.

    Example:
        server.Piper_speak("Hello, I am Nova.")
    """
    return speak(text, output_path=output_path, play=play)


def Piper_save(text, output_path="speech.wav"):
    """Save text as spoken audio in a WAV file without playing it.

    Returns the Path to the saved file.

    Example:
        server.Piper_save("Saved to a file", "Code/recordings/speech.wav")
    """
    return synthesize_to_wav(text, output_path)


def Piper_play(path):
    """Play an existing WAV file through the speakers."""
    gen = _get_stop_generation()
    with _speak_lock:
        if gen != _get_stop_generation():
            return False
        return play_wav(path, gen=gen)


def Piper_stop_speaking():
    """Stop Piper speech immediately and cancel any queued speech."""
    return stop_speaking()


# Lowercase aliases for people who prefer Python snake_case names.
piper_start = Piper_start
piper_speak = Piper_speak
piper_save = Piper_save
piper_play = Piper_play
piper_stop_speaking = Piper_stop_speaking
