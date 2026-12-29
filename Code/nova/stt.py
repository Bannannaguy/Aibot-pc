"""Speech-to-text (STT) using faster-whisper and native Windows microphones.

STT means "Speech To Text": it listens to audio and writes down the words.
Easy functions in this file:
    Whisper_start()                  -> load the Whisper model
    Whisper_record(path, seconds)    -> record from the microphone (fixed time)
    Whisper_transcribe(path)         -> turn an audio file into text
    Whisper_listen(path=None, ...)   -> record (voice-activated) then transcribe

Reliability design:
- Recording uses Windows `waveIn` (winmm.dll) with format negotiation (16 kHz,
  44.1 kHz, or 48 kHz 16-bit PCM) and multi-buffer queueing. Unlike legacy MCI,
  this does not silently fall back to 8 kHz/8-bit or fail on 32-bit-style format
  strings, and every recording is resampled to clean 16 kHz mono PCM.
- Voice-activated recording (`vad=True`, default for `listen`) keeps a ~350 ms
  pre-roll buffer so the first syllable is never cut off, starts when you speak,
  and stops automatically after ~1.2 seconds of silence (or a max time limit).
- Audio is DC-offset corrected and gain-normalized so quiet microphones are
  still loud and clear to Whisper. Dead/muted mics produce a specific, helpful
  error instead of Whisper hallucinations.
- Transcription uses Silero VAD filtering, a language hint (default English),
  repetition-loop protection, and hallucination/outro-phrase filtering.
"""

import ctypes
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from collections import deque
from ctypes import wintypes
from pathlib import Path

from . import config

# Protect model loading so two threads do not load two copies at once.
_model_lock = threading.Lock()
_model = None  # filled in by load_model(), kept loaded for faster recognition
# CTranslate2 inference is serialized so overlapping requests cannot corrupt
# decoder state or double GPU/CPU memory usage.
_transcribe_lock = threading.Lock()
# Only one microphone recording session at a time.
_record_lock = threading.Lock()
_cancel_event = threading.Event()
# Browser microphone state (reported by the web UI). Expires automatically so
# a closed or crashed tab can never block blurts or Nova's speech forever.
_browser_mic_lock = threading.Lock()
_browser_mic_until = 0.0


def load_model():
    """Load the faster-whisper model once and reuse it.

    Returns a WhisperModel. Raises RuntimeError with a helpful message if
    faster-whisper is not installed.
    """
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                try:
                    # The import is inside the function so importing Nova does
                    # not fail if faster-whisper is not installed yet.
                    from faster_whisper import WhisperModel
                except ImportError as exc:
                    raise RuntimeError(
                        "faster-whisper is not installed. Install it with: "
                        "python -m pip install faster-whisper"
                    ) from exc

                print(f"Loading Whisper model: {config.WHISPER_MODEL}")
                # First use may download the model into the Hugging Face cache.
                # device="cpu" runs Whisper on the CPU by default.
                # compute_type="int8" uses less memory and is faster on CPU.
                _model = WhisperModel(
                    config.WHISPER_MODEL,
                    device=config.WHISPER_DEVICE,
                    compute_type=config.WHISPER_COMPUTE_TYPE,
                )
    return _model


# ---------------------------------------------------------------------------
# Native Windows waveIn recording (winmm.dll)
# ---------------------------------------------------------------------------

_WAVE_MAPPER = 0xFFFFFFFF
_WHDR_DONE = 0x00000001
_WAVE_FORMAT_PCM = 1

_WINMM = None
_WINMM_STRUCTS = None


def _wavein_api():
    """Load and configure winmm.dll waveIn functions lazily (Windows only)."""
    global _WINMM, _WINMM_STRUCTS
    if _WINMM is not None:
        return _WINMM, _WINMM_STRUCTS
    if os.name != "nt":
        raise RuntimeError(
            "Direct microphone recording requires Windows (winmm.dll). "
            "Use Whisper_transcribe() with a recorded WAV file instead."
        )

    class WAVEFORMATEX(ctypes.Structure):
        _fields_ = [
            ("wFormatTag", wintypes.WORD),
            ("nChannels", wintypes.WORD),
            ("nSamplesPerSec", wintypes.DWORD),
            ("nAvgBytesPerSec", wintypes.DWORD),
            ("nBlockAlign", wintypes.WORD),
            ("wBitsPerSample", wintypes.WORD),
            ("cbSize", wintypes.WORD),
        ]

    class WAVEHDR(ctypes.Structure):
        _fields_ = [
            ("lpData", ctypes.c_void_p),
            ("dwBufferLength", wintypes.DWORD),
            ("dwBytesRecorded", wintypes.DWORD),
            ("dwUser", ctypes.c_void_p),
            ("dwFlags", wintypes.DWORD),
            ("dwLoops", wintypes.DWORD),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_void_p),
        ]

    class WAVEINCAPSW(ctypes.Structure):
        _fields_ = [
            ("wMid", wintypes.WORD),
            ("wPid", wintypes.WORD),
            ("vDriverVersion", wintypes.UINT),
            ("szPname", wintypes.WCHAR * 32),
            ("dwFormats", wintypes.DWORD),
            ("wChannels", wintypes.WORD),
            ("wReserved1", wintypes.WORD),
        ]

    winmm = ctypes.WinDLL("winmm")
    winmm.waveInGetNumDevs.restype = wintypes.UINT
    winmm.waveInGetDevCapsW.argtypes = [
        ctypes.c_size_t,
        ctypes.POINTER(WAVEINCAPSW),
        wintypes.UINT,
    ]
    winmm.waveInGetDevCapsW.restype = wintypes.DWORD
    winmm.waveInOpen.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.c_size_t,
        ctypes.POINTER(WAVEFORMATEX),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    winmm.waveInOpen.restype = wintypes.DWORD
    for name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
        fn = getattr(winmm, name)
        fn.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(WAVEHDR),
            wintypes.UINT,
        ]
        fn.restype = wintypes.DWORD
    for name in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
        fn = getattr(winmm, name)
        fn.argtypes = [wintypes.HANDLE]
        fn.restype = wintypes.DWORD

    _WINMM = winmm
    _WINMM_STRUCTS = (WAVEFORMATEX, WAVEHDR, WAVEINCAPSW)
    return _WINMM, _WINMM_STRUCTS


def _wavein_error_message(code, context):
    """Human-friendly explanation for common waveIn MMRESULT codes."""
    common = {
        2: "the microphone device was not found or is unplugged",
        6: "another application has exclusive access to the microphone",
        11: "the audio format was not accepted by this device",
        32: "the microphone is already open or in use by another application",
    }
    detail = common.get(int(code), f"Windows audio error code {code}")
    return f"Microphone failed to {context}: {detail}."


def list_microphones():
    """Return a list of Windows waveIn microphones ({index, name, channels})."""
    try:
        winmm, (_, _, Caps) = _wavein_api()
    except RuntimeError:
        return []
    count = int(winmm.waveInGetNumDevs())
    default_caps = Caps()
    winmm.waveInGetDevCapsW(
        ctypes.c_size_t(_WAVE_MAPPER), ctypes.byref(default_caps), ctypes.sizeof(Caps)
    )
    default_name = default_caps.szPname
    devices = []
    for index in range(count):
        caps = Caps()
        err = winmm.waveInGetDevCapsW(
            ctypes.c_size_t(index), ctypes.byref(caps), ctypes.sizeof(Caps)
        )
        if err == 0:
            devices.append(
                {
                    "index": index,
                    "name": caps.szPname,
                    "channels": int(caps.wChannels),
                    # WAVE_MAPPER reports as "Microsoft Sound Mapper" rather
                    # than the physical device name; when only one input
                    # exists it is also the mapper's device.
                    "is_default": bool(
                        (caps.szPname and caps.szPname == default_name)
                        or (index == 0 and count == 1)
                    ),
                }
            )
    return devices


def _audio_endpoint_levels():
    """Read-only check of Windows default capture & speaker volume/mute.

    Returns {"capture": {...}, "render": {...}} (missing keys on failure).
    Never changes volume or mute settings.
    """
    if os.name != "nt":
        return {}
    import uuid

    try:
        ole32 = ctypes.OleDLL("ole32")
        hr_init = ole32.CoInitializeEx(None, 2)
        initialized = hr_init in (0, 1)

        def _guid_bytes(text):
            return uuid.UUID(text).bytes_le

        def _method(obj_ptr, index, restype, *argtypes):
            vtable = ctypes.cast(
                obj_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            ).contents
            return ctypes.CFUNCTYPE(restype, *argtypes)(vtable[index])

        try:
            clsid = (ctypes.c_ubyte * 16).from_buffer_copy(
                _guid_bytes("BCDE0395-E52F-467C-8E3D-C4579291692E")
            )
            iid_enum = (ctypes.c_ubyte * 16).from_buffer_copy(
                _guid_bytes("A95664D2-9614-4F35-A746-DE8DB63617E6")
            )
            iid_vol = (ctypes.c_ubyte * 16).from_buffer_copy(
                _guid_bytes("5CDF2C82-841E-4546-9722-0CF74078229A")
            )
            p_enum = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(
                ctypes.byref(clsid), None, 23, ctypes.byref(iid_enum), ctypes.byref(p_enum)
            )
            if hr != 0 or not p_enum.value:
                return {}

            out = {}
            get_default = _method(
                p_enum.value, 4, ctypes.HRESULT,
                ctypes.c_void_p, ctypes.c_int, ctypes.c_uint,
                ctypes.POINTER(ctypes.c_void_p),
            )
            for key, flow in (("render", 0), ("capture", 1)):
                p_dev = ctypes.c_void_p()
                if get_default(p_enum.value, flow, 0, ctypes.byref(p_dev)) != 0:
                    continue
                try:
                    activate = _method(
                        p_dev.value, 3, ctypes.HRESULT,
                        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                    )
                    p_vol = ctypes.c_void_p()
                    if activate(
                        p_dev.value,
                        ctypes.c_void_p(ctypes.addressof(iid_vol)),
                        1, None, ctypes.byref(p_vol),
                    ) != 0 or not p_vol.value:
                        continue
                    try:
                        get_scalar = _method(
                            p_vol.value, 9, ctypes.HRESULT,
                            ctypes.c_void_p, ctypes.POINTER(ctypes.c_float),
                        )
                        get_mute = _method(
                            p_vol.value, 15, ctypes.HRESULT,
                            ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
                        )
                        vol = ctypes.c_float(0.0)
                        mute = ctypes.c_int(0)
                        vol_ok = get_scalar(p_vol.value, ctypes.byref(vol)) == 0
                        mute_ok = get_mute(p_vol.value, ctypes.byref(mute)) == 0
                        if vol_ok or mute_ok:
                            out[key] = {
                                "volume": round(vol.value, 3) if vol_ok else None,
                                "muted": bool(mute.value) if mute_ok else False,
                            }
                    finally:
                        _method(p_vol.value, 2, ctypes.c_ulong, ctypes.c_void_p)(p_vol.value)
                finally:
                    _method(p_dev.value, 2, ctypes.c_ulong, ctypes.c_void_p)(p_dev.value)
            return out
        finally:
            if p_enum.value:
                _method(p_enum.value, 2, ctypes.c_ulong, ctypes.c_void_p)(p_enum.value)
            if initialized:
                ole32.CoUninitialize()
    except Exception:
        return {}


def _resolve_device_id(device):
    """Turn a device index, name substring, or None into a waveIn device ID."""
    devices = list_microphones()
    requested = config.MIC_DEVICE if device is None else device
    if requested is None or requested == "" or requested == "default":
        return _WAVE_MAPPER, None
    if isinstance(requested, str) and requested.strip().lstrip("-").isdigit():
        requested = int(requested)
    if isinstance(requested, int):
        if not any(d["index"] == requested for d in devices):
            available = ", ".join(f"{d['index']}: {d['name']}" for d in devices)
            raise RuntimeError(
                f"Microphone index {requested} was not found. Available: "
                f"{available or 'none'}"
            )
        return requested, requested

    needle = str(requested).lower()
    for d in devices:
        if needle in d["name"].lower():
            return d["index"], d["index"]
    available = ", ".join(f"{d['index']}: {d['name']}" for d in devices)
    raise RuntimeError(
        f"No microphone matching {requested!r} was found. Available: "
        f"{available or 'none'}"
    )


def _open_wavein_stream(device=None, preferred_rates=(16000, 44100, 48000)):
    """Open waveIn with the best supported 16-bit PCM format.

    Returns (handle, rate, channels, device_id). Tries 16 kHz first, then common
    native sound-card rates (44.1/48 kHz) so driver-specific format limits never
    break recording. Windows' wave mapper handles rate conversion on the fly.
    """
    winmm, (Format, _Hdr, _Caps) = _wavein_api()
    dev_id, explicit_index = _resolve_device_id(device)

    candidates = []
    for rate in preferred_rates:
        candidates.append((rate, 1))
        if rate != 16000:
            candidates.append((rate, 2))

    errors = []
    for rate, channels in candidates:
        fmt = Format(1, channels, rate, rate * channels * 2, channels * 2, 16, 0)
        handle = wintypes.HANDLE()
        err = winmm.waveInOpen(
            ctypes.byref(handle),
            dev_id,
            ctypes.byref(fmt),
            None,
            None,
            0,  # CALLBACK_NULL
        )
        if err == 0:
            return handle, rate, channels, dev_id
        errors.append(f"{rate}Hz/{channels}ch: error {err}")

    # If a specific configured device failed to open (unplugged or busy), also
    # try the Windows default input device as a fallback before giving up.
    if dev_id != _WAVE_MAPPER:
        fallback = _open_default_wavein(winmm, Format, preferred_rates)
        if fallback is not None:
            return fallback

    raise RuntimeError(
        "Microphone failed to open with any supported audio format. "
        "Tried: "
        + "; ".join(errors[:3])
        + ". Close other apps using the mic (or disable exclusive mode) or "
        "choose another device with NOVA_MIC_DEVICE."
    )


def _open_default_wavein(winmm, Format, preferred_rates):
    for rate in preferred_rates:
        for channels in ((1, 2) if rate != 16000 else (1,)):
            fmt = Format(1, channels, rate, rate * channels * 2, channels * 2, 16, 0)
            handle = wintypes.HANDLE()
            if (
                winmm.waveInOpen(
                    ctypes.byref(handle), _WAVE_MAPPER, ctypes.byref(fmt), None, None, 0
                )
                == 0
            ):
                return handle, rate, channels, _WAVE_MAPPER
    return None


def _blocks_to_mono_float(block_bytes, channels, width=2):
    """Convert PCM bytes of one audio block to mono float32 (-1.0..1.0).

    For multi-channel arrays we keep the channel with the strongest RMS level
    instead of averaging, because some laptop mic arrays mix two channels whose
    phases partially cancel when averaged together.
    """
    import numpy as np

    if not block_bytes:
        return np.zeros(0, dtype=np.float32)
    if width == 2:
        raw = np.frombuffer(block_bytes, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        raw = (np.frombuffer(block_bytes, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raw = np.frombuffer(block_bytes, dtype="<i4").astype(np.float32) / 2147483648.0
    if channels > 1:
        usable = (len(raw) // channels) * channels
        if usable == 0:
            return np.zeros(0, dtype=np.float32)
        matrix = raw[:usable].reshape(-1, channels)
        rms_per_channel = np.sqrt(np.mean(matrix * matrix, axis=0))
        best = int(np.argmax(rms_per_channel))
        return matrix[:, best].astype(np.float32)
    return raw.astype(np.float32)


def _resample_to_16k(samples, sample_rate):
    """Resample mono float32 audio to 16000 Hz."""
    import numpy as np

    if sample_rate == 16000 or len(samples) == 0:
        return samples.astype(np.float32)
    target_rate = 16000
    new_length = max(1, int(round(len(samples) * target_rate / sample_rate)))
    # Exact integer decimation (e.g. 48k -> 16k is 3:1) is clean and fast; for
    # other ratios interpolate between sample positions.
    ratio = sample_rate / target_rate
    if abs(ratio - round(ratio)) < 1e-6 and round(ratio) >= 1:
        factor = int(round(ratio))
        usable = (len(samples) // factor) * factor
        if usable > 0:
            return samples[:usable].reshape(-1, factor).mean(axis=1).astype(np.float32)
    old_positions = np.arange(len(samples), dtype=np.float64)
    new_positions = np.linspace(0.0, len(samples) - 1, num=new_length)
    return np.interp(new_positions, old_positions, samples).astype(np.float32)


def _speech_rms_and_peak(samples):
    """Return (speech_rms, peak) using the loudest 20% of 50 ms frames.

    Using the loudest frames rather than whole-clip RMS keeps pauses and silence
    at the start/end from underestimating how loud the person's voice is.
    """
    import numpy as np

    if len(samples) == 0:
        return 0.0, 0.0
    peak = float(np.max(np.abs(samples)))
    frame = 800  # 50 ms at 16 kHz
    n_frames = max(1, len(samples) // frame)
    energies = []
    for i in range(n_frames):
        chunk = samples[i * frame : (i + 1) * frame]
        energies.append(float(np.sqrt(np.mean(chunk * chunk))) if len(chunk) else 0.0)
    energies.sort(reverse=True)
    top_count = max(1, len(energies) // 5)
    speech_rms = sum(energies[:top_count]) / top_count
    return speech_rms, peak


def _normalize_for_whisper(samples, sample_rate, device_label="default"):
    """Resample, remove DC offset, check for dead mic, and normalize gain."""
    import numpy as np

    audio = _resample_to_16k(samples, sample_rate)
    if len(audio) == 0:
        return audio
    audio = audio - float(np.mean(audio))
    _speech_rms, peak = _speech_rms_and_peak(audio)

    # A healthy digital mic picks up at least a few dozen LSBs of room tone/voice.
    # Below ~0.0004 peak (<13/32768) the input is effectively digital zero
    # (muted, wrong input device, or disconnected mic).
    if peak < 0.0004:
        raise RuntimeError(
            f"Microphone ({device_label}) returned near-silent audio "
            f"(peak level {peak:.5f}). In Windows open Settings > System > Sound "
            "> Input: choose your microphone, raise its Input volume (try 80-100, "
            "or enable Microphone Boost in More sound settings), make sure it is "
            "not muted, and allow microphone access for desktop apps."
        )

    speech_rms, peak = _speech_rms_and_peak(audio)
    # Normalize speech energy to ~0.12 RMS (comfortable speech volume) with
    # bounded gain so quiet mics are boosted but pure background noise is not.
    target_rms = 0.12
    gain = 1.0
    if speech_rms > 1e-6:
        gain = min(80.0, max(1.0, target_rms / speech_rms))
    # Never clip; leave headroom for Whisper.
    if peak * gain > 0.92:
        gain = 0.92 / max(peak, 1e-6)
    return np.clip(audio * gain, -0.98, 0.98).astype(np.float32)


def _write_pcm_wav(path, samples_16k):
    """Write float32 16 kHz mono samples to a standard 16-bit PCM WAV file."""
    import numpy as np

    pcm = (np.clip(samples_16k, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(pcm.tobytes())


def _capture_wavein(
    seconds=5,
    device=None,
    vad=True,
    silence_seconds=None,
    max_seconds=None,
    start_timeout=None,
):
    """Record audio from Windows waveIn and return (float32_16k, device_label)."""
    import numpy as np

    winmm, (_Format, Hdr, _Caps) = _wavein_api()

    handle, rate, channels, dev_id = _open_wavein_stream(device=device)
    label = f"device {dev_id}" if dev_id != _WAVE_MAPPER else "Windows default input"

    # 50 ms blocks: small enough for responsive voice-activity detection.
    block_frames = max(1, int(rate * 0.05))
    block_size = block_frames * channels * 2
    block_seconds = block_frames / float(rate)
    num_buffers = 12

    buffers = []
    headers = []
    header_size = ctypes.sizeof(Hdr)
    fixed_seconds = max(0.2, float(seconds))
    vad = bool(vad)
    max_dur = max(1.0, float(max_seconds or config.MIC_MAX_SECONDS))
    silence_dur = max(0.4, float(silence_seconds or config.MIC_SILENCE_SECONDS))
    wait_start = max(1.0, float(start_timeout or config.MIC_START_TIMEOUT))

    started = False
    try:
        for _ in range(num_buffers):
            buf = (ctypes.c_ubyte * block_size)()
            hdr = Hdr(ctypes.cast(buf, ctypes.c_void_p), block_size, 0, None, 0, 0, None, None)
            err = winmm.waveInPrepareHeader(handle, ctypes.byref(hdr), header_size)
            if err != 0:
                raise RuntimeError(_wavein_error_message(err, "prepare audio buffer"))
            buffers.append(buf)
            headers.append(hdr)
        # Keep a deque of pending (not yet harvested) buffer indices in FIFO order.
        pending = deque()
        for i in range(num_buffers):
            err = winmm.waveInAddBuffer(handle, ctypes.byref(headers[i]), header_size)
            if err != 0:
                raise RuntimeError(_wavein_error_message(err, "queue audio buffer"))
            pending.append(i)
        started = True
        err = winmm.waveInStart(handle)
        if err != 0:
            raise RuntimeError(_wavein_error_message(err, "start recording"))

        preroll_max = max(2, int(round(0.35 / block_seconds)))  # ~350 ms
        preroll = deque(maxlen=preroll_max)
        recorded = []
        noise_rms = None
        speech_blocks = 0
        speech_started = False
        last_speech_at = 0.0
        t_start = time.monotonic()
        done = False

        def process_block(audio_block):
            nonlocal noise_rms, speech_blocks, speech_started, last_speech_at
            if _cancel_event.is_set():
                return False
            rms = float(np.sqrt(np.mean(audio_block * audio_block))) if len(audio_block) else 0.0
            if noise_rms is None:
                noise_rms = rms
            # Update ambient noise floor slowly, ignoring loud speech bursts.
            if rms < max(0.02, noise_rms * 3.0):
                noise_rms = 0.97 * noise_rms + 0.03 * rms

            now = time.monotonic()
            if not vad:
                recorded.append(audio_block)
                return now - t_start < fixed_seconds

            if not speech_started:
                preroll.append(audio_block)
                # Adaptive trigger: above background noise floor with a safe
                # absolute floor for near-silent rooms.
                threshold = max(0.0012, min(0.03, noise_rms * 2.8))
                if rms >= threshold:
                    speech_blocks += 1
                else:
                    speech_blocks = max(0, speech_blocks - 1)
                if speech_blocks >= 3:  # ~150 ms of sustained sound
                    speech_started = True
                    last_speech_at = now
                    # Include pre-roll so the first consonant is never cut off.
                    recorded.extend(list(preroll))
                    preroll.clear()
                    return True
                if now - t_start >= wait_start:
                    raise RuntimeError(
                        "No speech detected from the microphone (heard only "
                        f"background silence for {int(now - t_start)}s). Try "
                        "speaking louder/closer, or check Windows Sound > Input "
                        "volume and mute."
                    )
                return True

            # Already in speech: track silence pauses with hysteresis.
            threshold = max(0.0012, min(0.03, noise_rms * 2.2))
            if rms >= threshold * 0.85:
                last_speech_at = now
            if now - last_speech_at >= silence_dur:
                return False
            return now - t_start < max_dur

        while not done:
            harvested_any = False
            while pending and (headers[pending[0]].dwFlags & _WHDR_DONE):
                idx = pending.popleft()
                hdr = headers[idx]
                raw = (
                    ctypes.string_at(hdr.lpData, hdr.dwBytesRecorded)
                    if hdr.dwBytesRecorded
                    else b""
                )
                mono = _blocks_to_mono_float(raw, channels, width=2)
                keep_going = process_block(mono)
                harvested_any = True

                # Stop harvesting further old buffers once stop condition hit.
                if not keep_going:
                    done = True
                    # Put unprocessed already-completed blocks nowhere; just
                    # release this buffer and stop below.
                    winmm.waveInUnprepareHeader(handle, ctypes.byref(hdr), header_size)
                    break

                # Re-queue buffer so waveIn never starves of buffers.
                winmm.waveInUnprepareHeader(handle, ctypes.byref(hdr), header_size)
                hdr.dwBytesRecorded = 0
                if winmm.waveInPrepareHeader(handle, ctypes.byref(hdr), header_size) == 0:
                    if winmm.waveInAddBuffer(handle, ctypes.byref(hdr), header_size) == 0:
                        pending.append(idx)

            if not done and not harvested_any:
                time.sleep(0.01)

    finally:
        # Stop & reset returns all queued buffers so they can be unprepared.
        if started:
            try:
                winmm.waveInStop(handle)
            except Exception:
                pass
            try:
                winmm.waveInReset(handle)
            except Exception:
                pass
        for hdr in headers:
            try:
                winmm.waveInUnprepareHeader(handle, ctypes.byref(hdr), header_size)
            except Exception:
                pass
        try:
            winmm.waveInClose(handle)
        except Exception:
            pass

    if not recorded:
        return np.zeros(0, dtype=np.float32), label
    combined = np.concatenate(recorded).astype(np.float32)
    return combined, label


def record_audio(
    output_path,
    seconds=5,
    device=None,
    vad=False,
    silence_seconds=None,
    max_seconds=None,
    start_timeout=None,
):
    """Record from the microphone into a 16 kHz mono WAV file.

    Args:
        output_path: Destination WAV path (str or Path).
        seconds: Recording duration when `vad=False` (default 5 seconds).
        device: Optional microphone index or name substring (defaults to
                `NOVA_MIC_DEVICE` or Windows default microphone).
        vad: When True, use voice-activity detection: wait for speech, then
             stop automatically after `silence_seconds` of quiet.
        silence_seconds: Silence duration that ends VAD recording (~1.2s).
        max_seconds: Maximum recording length for VAD (default 20s).
        start_timeout: Maximum time to wait for speech to begin (default 8s).
    """
    if not _record_lock.acquire(blocking=False):
        raise RuntimeError(
            "The microphone is already recording another request. "
            "Wait a few seconds and try again."
        )
    try:
        _cancel_event.clear()
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        samples, label = _capture_wavein(
            seconds=seconds,
            device=device,
            vad=vad,
            silence_seconds=silence_seconds,
            max_seconds=max_seconds,
            start_timeout=start_timeout,
        )
        if _cancel_event.is_set():
            raise RuntimeError("Microphone recording was cancelled.")
        clean = _normalize_for_whisper(samples, 16000, device_label=label)
        if len(clean) < 1600:
            raise RuntimeError(
                "Recording was too short to understand. Hold MIC a little "
                "longer or speak right after it says LISTENING."
            )
        _write_pcm_wav(output_path, clean)
        return output_path
    finally:
        _record_lock.release()


def is_recording():
    """Return True while a server-side microphone recording is running."""
    return _record_lock.locked()


def cancel_recording():
    """Cancel an in-progress server-side microphone recording."""
    _cancel_event.set()
    return True


def set_browser_mic_active(active, ttl=45.0):
    """Report whether a browser tab is actively recording from its mic.

    Expires automatically after `ttl` seconds so a closed/crashed tab can
    never leave Nova's blurt or speech systems blocked forever.
    """
    global _browser_mic_until
    with _browser_mic_lock:
        _browser_mic_until = (
            time.monotonic() + max(5.0, float(ttl)) if active else 0.0
        )
    return True


def is_browser_mic_active():
    with _browser_mic_lock:
        return time.monotonic() < _browser_mic_until


def is_mic_active():
    """Return True if any microphone (server or browser) is recording now."""
    return is_recording() or is_browser_mic_active()


def set_mic_device(device):
    """Choose which PC microphone is used for server-side recordings.

    `device` may be a waveIn device index (int or numeric string), a name
    substring, or None/"default" for the Windows default input device.
    Raises ValueError when the device cannot be found.
    """
    if device is None or (
        isinstance(device, str)
        and device.strip().lower() in ("", "default", "auto")
    ):
        config.MIC_DEVICE = None
        return True
    try:
        _dev_id, explicit_index = _resolve_device_id(device)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    config.MIC_DEVICE = explicit_index
    return True


# ---------------------------------------------------------------------------
# Audio file loading and transcription
# ---------------------------------------------------------------------------


def _read_wav(audio_path):
    """Read a WAV file and return mono float audio as a numpy array.

    Supports 8-bit, 16-bit, 24-bit (via raw bytes), 32-bit PCM, and 32-bit IEEE
    float WAVs (e.g. from browser or recorder exports). Mixes multi-channel to
    mono and resamples to 16 kHz.
    """
    import numpy as np

    with wave.open(str(audio_path), "rb") as wav:
        channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
        sample_rate = wav.getframerate()
        raw = wav.readframes(wav.getnframes())

    if sample_width == 2:
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sample_width == 1:
        samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sample_width == 4:
        # 32-bit integer PCM (IEEE float WAVs usually use non-WAV PCM tags;
        # try int32 first which is standard for wave module-written files).
        samples = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    elif sample_width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        ints = (
            b[:, 0].astype(np.int32)
            | (b[:, 1].astype(np.int32) << 8)
            | (b[:, 2].astype(np.int32) << 16)
        )
        ints = np.where(ints & 0x800000, ints - 0x1000000, ints)
        samples = ints.astype(np.float32) / 8388608.0
    else:
        raise RuntimeError(
            f"Unsupported WAV sample width: {sample_width} bytes. "
            "Use a 16-bit PCM WAV file."
        )

    if channels > 1 and len(samples) >= channels:
        samples = samples[: (len(samples) // channels) * channels].reshape(-1, channels)
        rms_per_ch = np.sqrt(np.mean(samples * samples, axis=0))
        samples = samples[:, int(np.argmax(rms_per_ch))]

    return _resample_to_16k(samples.astype(np.float32), sample_rate)


def _load_audio(audio_path):
    """Load any audio file as 16 kHz mono float audio for Whisper.

    WAV files are read directly. Other formats are converted to a temporary
    WAV using ffmpeg when it is installed.
    """
    audio_path = Path(audio_path)
    if audio_path.suffix.lower() == ".wav":
        return _read_wav(audio_path)

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            f"Unsupported audio format: {audio_path.suffix}. "
            "Use a WAV file or install ffmpeg."
        )

    temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    temp_path = temp.name
    temp.close()
    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i", str(audio_path),
                "-ar", "16000",
                "-ac", "1",
                "-c:a", "pcm_s16le",
                temp_path,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or "").strip()
            raise RuntimeError(f"ffmpeg could not convert audio: {detail}")
        return _read_wav(temp_path)
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass


# Known Whisper "credits/outro" hallucinations that appear on non-speech audio.
_JUNK_PHRASES = {
    "",
    ".",
    "...",
    "thank you for watching",
    "thanks for watching",
    "thank you for watching!",
    "thanks for watching!",
    "please subscribe",
    "like and subscribe",
    "subscribe to my channel",
    "subtitles by",
    "captioned by",
    "amara.org",
    "www.mooji.org",
}


def _is_valid_transcript(text):
    """Filter out hallucinated captions, punctuation-only output, and loops."""
    cleaned = " ".join(str(text or "").split()).strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower().strip()
    stripped = re.sub(r"[\s\.\!\?\,]+", " ", lowered).strip()
    if lowered in _JUNK_PHRASES or stripped in _JUNK_PHRASES:
        return ""
    # Reject pure punctuation strings like "..." or "!!!".
    if not re.search(r"[A-Za-z0-9]", cleaned):
        return ""
    # Reject single-word repetition loops ("you you you you you").
    words = stripped.split()
    if len(words) >= 4 and len(set(words)) == 1:
        return ""
    return cleaned


def transcribe(audio_path, language=None):
    """Turn an audio file into text with Whisper.

    Args:
        audio_path: Path to a WAV/MP3/etc. audio file.
        language: Optional ISO language code ("en"); defaults to
                  `NOVA_WHISPER_LANGUAGE` (English by default; pass "auto" to
                  auto-detect).

    Returns:
        The recognized text as one string (empty string if nothing was said).
    """
    audio_path = Path(audio_path)
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    audio = _load_audio(audio_path)
    if len(audio) < 800:
        return ""
    import numpy as np

    # Remove DC offset first so a constant offset cannot masquerade as sound.
    audio = audio - float(np.mean(audio))
    # Gentle normalization for pre-recorded files (quiet clips become clear).
    peak = float(abs(audio).max()) if len(audio) else 0.0
    if peak < 0.0004:
        return ""  # pure silence: Whisper hallucinates on pure silence
    speech_rms, _ = _speech_rms_and_peak(audio)
    if speech_rms > 1e-6 and speech_rms < 0.12:
        gain = min(50.0, 0.12 / speech_rms)
        gain = min(gain, 0.92 / max(peak, 1e-6))
        audio = (audio * gain).astype("float32")

    model = load_model()
    lang = language
    if lang is None:
        lang = config.WHISPER_LANGUAGE
    if isinstance(lang, str) and lang.strip().lower() in ("", "auto"):
        lang = None

    base_kwargs = {
        "language": lang,
        "task": "transcribe",
        "beam_size": 5,
        # Prevent the model from feeding its own hallucinations forward.
        "condition_on_previous_text": False,
        "no_speech_threshold": 0.6,
        "log_prob_threshold": -1.0,
        "compression_ratio_threshold": 2.4,
        "initial_prompt": config.WHISPER_INITIAL_PROMPT or None,
    }

    with _transcribe_lock:
        segments = None
        try:
            segments, _info = model.transcribe(
                audio,
                vad_filter=True,
                vad_parameters={
                    "threshold": 0.5,
                    "min_silence_duration_ms": 350,
                    "speech_pad_ms": 250,
                },
                **base_kwargs,
            )
            pieces = []
            for segment in segments:
                # Double-check low-confidence non-speech segments that slipped past.
                no_speech = float(getattr(segment, "no_speech_prob", 0.0) or 0.0)
                avg_log = float(getattr(segment, "avg_logprob", 0.0) or 0.0)
                if no_speech > 0.8 and avg_log < -0.8:
                    continue
                pieces.append(segment.text.strip())
            text = _is_valid_transcript(" ".join(p for p in pieces if p))
            if text:
                return text
            return ""
        except Exception as first_exc:
            # If Silero VAD fails for any environment reason, retry without it
            # so the user still gets a transcription.
            print(f"Note: Whisper VAD pass failed ({first_exc}); retrying without VAD.")
            try:
                segments, _info = model.transcribe(audio, vad_filter=False, **base_kwargs)
                pieces = [s.text.strip() for s in segments if s.text and s.text.strip()]
                return _is_valid_transcript(" ".join(pieces))
            except Exception as exc:
                raise RuntimeError(f"Speech recognition failed: {exc}") from exc


def listen(
    audio_path=None,
    seconds=5,
    device=None,
    vad=True,
    silence_seconds=None,
    max_seconds=None,
    start_timeout=None,
    language=None,
):
    """Get text from speech.

    If audio_path is given, transcribe that file.
    If audio_path is None, record from the microphone and transcribe.
    With `vad=True` (default for listening), recording starts on your voice and
    stops automatically after a short silence instead of cutting off at 5s.
    Pass `vad=False` to record a fixed `seconds` duration instead.
    """
    if audio_path is not None:
        return transcribe(audio_path, language=language)

    temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    temp_path = temp.name
    temp.close()
    try:
        record_audio(
            temp_path,
            seconds=seconds,
            device=device,
            vad=vad,
            silence_seconds=silence_seconds,
            max_seconds=max_seconds,
            start_timeout=start_timeout,
        )
        return transcribe(temp_path, language=language)
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass


# ---- Simple Arduino-style named functions ----------------------------------
def Whisper_start():
    """Load the Whisper model into memory now instead of on first use.

    Call this once at the start of a voice script if you want the first
    transcription to be fast:

        import server
        server.Whisper_start()

    Returns True when the model is ready.
    """
    load_model()
    return True


def Whisper_record(output_path=None, seconds=5, device=None, vad=False):
    """Record from the microphone into a WAV file.

    By default records for `seconds` seconds (fixed length, `vad=False`).
    Pass `vad=True` to record until you stop speaking. With no output_path,
    saves to `Code/recordings/recording.wav` (16 kHz mono 16-bit PCM).
    """
    if output_path is None:
        output_path = config.DEFAULT_RECORDING_FILE
    return record_audio(output_path, seconds=seconds, device=device, vad=vad)


def Whisper_transcribe(audio_path, language=None):
    """Turn an audio file into text with Whisper."""
    return transcribe(audio_path, language=language)


def Whisper_listen(
    audio_path=None,
    seconds=5,
    device=None,
    vad=True,
    max_seconds=None,
    silence_seconds=None,
    start_timeout=None,
):
    """Record from the mic (or use a file) and return the text.

    With `vad=True` (default), waits for your voice and stops automatically
    after a short silence (up to `max_seconds`, default 20s).
    Pass `vad=False` to record a fixed `seconds` duration.
    """
    return listen(
        audio_path=audio_path,
        seconds=seconds,
        device=device,
        vad=vad,
        silence_seconds=silence_seconds,
        max_seconds=max_seconds,
        start_timeout=start_timeout,
    )


def Whisper_list_microphones():
    """Return available Windows microphones ({index, name, channels})."""
    return list_microphones()


def Whisper_set_mic_device(device=None):
    """Set the PC microphone used by server recordings (index, name, or None)."""
    return set_mic_device(device)


def Whisper_cancel_recording():
    """Cancel a server-side microphone recording currently in progress."""
    return cancel_recording()


def Whisper_mic_status():
    """Return microphone and STT status for diagnostics."""
    return {
        "recording": is_recording(),
        "browser_mic_active": is_browser_mic_active(),
        "mic_active": is_mic_active(),
        "speaking_tts": _tts_speaking(),
        "devices": list_microphones(),
        "audio": _audio_endpoint_levels(),
        "configured_device": config.MIC_DEVICE,
        "whisper_model": config.WHISPER_MODEL,
        "model_loaded": _model is not None,
        "language": config.WHISPER_LANGUAGE,
    }


def _tts_speaking():
    from . import tts

    return tts.is_speaking()


# Lowercase aliases for people who prefer Python snake_case names.
whisper_start = Whisper_start
whisper_record = Whisper_record
whisper_transcribe = Whisper_transcribe
whisper_listen = Whisper_listen
whisper_list_microphones = Whisper_list_microphones
whisper_mic_status = Whisper_mic_status
whisper_set_mic_device = Whisper_set_mic_device
whisper_cancel_recording = Whisper_cancel_recording
