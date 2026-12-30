# Nova Library Documentation

Nova is a local AI assistant for **Windows**. Run it as a web app, use the
terminal chat loop, or import it from your own Python scripts like an Arduino
library.

All main functions live in **`Code/server.py`**. The named Arduino-style
functions say which tool they control:

- `Ollama_*` — chat and model control
- `Whisper_*` — speech-to-text
- `Piper_*` — text-to-speech
- `Camera_*` — webcam photo capture
- `Blurt_*` — spontaneous remarks

Shorter aliases (`chat`, `stream_chat`, `speak`, `listen`, `transcribe`, etc.)
are also provided for compatibility.

For troubleshooting findings and design decisions from the voice, memory, and
mood fixes, see [`RESEARCH_NOTES.md`](./RESEARCH_NOTES.md).

---

## Quick Start

### Install dependencies

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install httpx ollama piper-tts faster-whisper
ollama pull gemma4:e4b-it-qat
ollama pull qwen3.5:0.8b
```

Place a Piper voice at `voices/glados/glados_piper_medium.onnx` (or set
`NOVA_VOICE` to another `.onnx` file). For PC webcam capture, also install
OpenCV with `python -m pip install opencv-python`.

### Run the web interface

```powershell
.\.venv\Scripts\python.exe Code\main.py
# or
.\.venv\Scripts\python.exe Code\server.py
```

Then open `http://127.0.0.1:8765` in a browser. Press **Ctrl+C** to stop; Nova
unloads its Ollama models on exit. For terminal chat, run
`.\.venv\Scripts\python.exe Code\main.py --chat`.

### Use Nova from Python

Add `Code/` to your import path, then `import server`.

```python
import sys
sys.path.insert(0, "Code")
import server

server.Ollama_start()                      # start Ollama + load chat model
reply = server.Ollama_chat("Hello Nova")   # talk to Ollama
print(reply)
server.Piper_speak(reply)                  # speak with Piper

path = server.Whisper_record(seconds=5)    # record microphone
text = server.Whisper_transcribe(path)     # speech to text with Whisper
```

### Named Functions (Quick List)

```python
# Ollama
server.Ollama_start()             # start Ollama if needed + load model
server.Ollama_chat("hello")       # send message, get full reply text
server.Ollama_stream("hello")     # yield reply pieces as they are written
server.Ollama_stop()              # unload models from RAM (also automatic on exit)

# Whisper (speech-to-text)
server.Whisper_start()            # load Whisper model now
server.Whisper_record()           # record fixed 5s -> returns WAV Path (vad=False)
server.Whisper_record(seconds=8)  # record fixed 8 seconds
server.Whisper_transcribe(path)   # audio file -> text (language=None optional)
server.Whisper_listen()           # voice-activated record + transcribe (vad=True)
server.Whisper_list_microphones() # -> [{"index", "name", "channels"}, ...]
server.Whisper_set_mic_device(i)  # choose PC mic by index, name substring, or None
server.Whisper_mic_status()       # dict: devices, mic_active, audio levels, etc.
server.Whisper_cancel_recording() # cancel an in-progress server recording

# Piper (text-to-speech)
server.Piper_start()              # load Piper voice now
server.Piper_speak("hello")       # say it out loud (serialized)
server.Piper_save("hello", "out.wav")  # save WAV without playing
server.Piper_play("out.wav")      # play an existing WAV
server.Piper_stop_speaking()      # cut off audio now + drop queued utterances

# Camera (webcam via OpenCV)
server.Camera_start()             # open webcam now -> True
server.Camera_capture_base64()    # RAM-only base64 JPEG (no file written)
server.Camera_capture()           # explicit save -> Path in Code/captures/
server.Camera_capture("shot.jpg") # explicit save to a specific file
server.Camera_cleanup()           # delete expired/excess `capture-*` files now
server.Camera_status()            # dict: opencv_installed, opened, available, index
server.Camera_stop()              # release webcam

# Blurts (spontaneous remarks)
server.Blurt_start()              # start blurting (~every 3 min by default)
server.Blurt_configure(interval=180, camera=False, enabled=True)
server.Blurt_now()                # trigger one blurt now (background thread)
server.Blurt_status()             # dict: enabled, interval, camera, last_id, ...
server.Blurt_stop()               # stop the blurt background thread
```

---

## Library Structure

```text
Code/
  main.py              <-- main program loop and web server startup
  server.py            <-- import this: all easy functions
  nova/
    config.py          <-- settings and file paths
    backend.py         <-- main app logic (chat, memories, mood)
    ollama.py          <-- Ollama chat, streaming, keep-alive, exit cleanup
    memory.py          <-- saved memories
    mood.py            <-- mood value
    tts.py             <-- Piper text-to-speech + waveOut playback & stop control
    stt.py             <-- Whisper speech-to-text + waveIn VAD recording
    camera.py          <-- OpenCV webcam capture (RAM-only or saved) + helpers
    blurt.py           <-- spontaneous blurt loop and in-memory queue
    html_server.py     <-- web routes and static files
    modules/           <-- auto-loaded plug-in modules + templates
  examples/            <-- small example scripts
  static/              <-- web page files
```

You normally only need `server.py`. The files in `nova/` are the lower-level
parts that `server.py` uses.

---

## Ollama Model Lifecycle

- **Chat model:** `gemma4:e4b-it-qat` (`NOVA_MODEL`). Streaming chat requests
  send `{"think": False, "stream": True, "keep_alive": config.KEEP_ALIVE, ...}`,
  so reasoning output is suppressed and only the reply text is streamed.
- **Decision model:** `qwen3.5:0.8b` (`NOVA_DECISION_MODEL`) classifies
  ambiguous memories and computes subtle mood changes in the background.
  Decision-model calls use `format="json"` and `think=False`. Disabling thinking
  is important for reasoning-capable models like `qwen3.5`: otherwise the model
  puts chain-of-thought in a separate `thinking` field and leaves the JSON
  `content` empty.
- **Staying loaded:** `NOVA_KEEP_ALIVE` defaults to `-1` (sent as a JSON number,
  meaning "keep loaded forever"). Nova sends this on every request, which
  overrides Ollama's server-wide `OLLAMA_KEEP_ALIVE` even if it is set to `0s`.
- **Unloading on exit:** `Code/nova/ollama.py` registers an `atexit` hook and
  `Code/main.py` / `Code/nova/html_server.py` clean up in `finally` blocks.
  When the Python process ends (Ctrl+C, normal exit, `sys.exit()`, or an
  uncaught exception), `Ollama_stop()` sends `keep_alive=0` for both models to
  release RAM. Ollama itself keeps running. A `_loaded` flag prevents redundant
  unloads if a script already called `Ollama_stop()`.
- **Hard kill caveat:** Task Manager *End task* terminates the process without
  running Python cleanup. Run `ollama stop gemma4:e4b-it-qat` manually in that
  case.

---

## API Reference

### Setup

#### `server.initialize()`

Loads the saved system prompt, memories, and mood from disk. You usually do not
need to call this yourself because every function calls it automatically the
first time it is needed.

```python
summary = server.initialize()
print(summary)  # {"memories": 3, "mood": 0}
```

---

### Ollama (chat)

#### `server.Ollama_start(wait_seconds=15)`

Starts `ollama serve` if it is not already running, waits for it to respond, and
preloads the chat model (warm-up with `keep_alive=config.KEEP_ALIVE`). Returns
`True` when ready, or `False` if Ollama could not start.

```python
if server.Ollama_start():
    print("Ollama is ready")
```

#### `server.Ollama_chat(message, images=None)`

Sends one message to Ollama and returns Nova's complete reply as a string. Mood
and memory updates happen automatically. `images` is an optional list of up to
4 base64 JPEG/PNG strings (or `data:image/...;base64,...` URLs) and requires a
vision-capable `NOVA_MODEL`. Chat history stores only text, so images are sent
only for the current turn.

```python
reply = server.Ollama_chat("What are you working on today?")
print(reply)
```

#### `server.Ollama_stream(message, images=None)`

A generator that yields reply text pieces as Ollama writes them. This is what
the web interface uses for its streaming **TRANSMIT** button. Also accepts
optional base64 `images`.

```python
for piece in server.Ollama_stream("Tell me a short joke"):
    print(piece, end="", flush=True)
```

#### `server.Ollama_stop()`

Unloads Nova's models from Ollama memory by sending `keep_alive=0` for
`NOVA_MODEL` and `NOVA_DECISION_MODEL`. Ollama itself keeps running. Nova calls
this automatically when a script exits, so calling it manually is optional.

```python
server.Ollama_stop()
```

#### `server.reset_chat()`

Clears conversation history. The system prompt, memories, and mood stay.

```python
server.reset_chat()
```

#### `server.get_history()`

Returns the current conversation as a list of role/content dictionaries:

```python
history = server.get_history()
# [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "..."}]
```

---

### Memories

Memories have 20 categories: `short_term`, `personal`, `preferences`,
`routine`, `projects`, `work`, `education`, `family`, `relationships`, `pets`,
`health`, `location`, `hobbies`, `goals`, `skills`, `technology`, `devices`,
`possessions`, `important_dates`, and `general`. Categories separate common
facts so preferences, projects, work, family, pets, and interests do not all
fall into `general`; small spelling mistakes in "favorite" are recognized too.
Memories use Nova's point of view: facts about Nova use `I`/`my`, while
first-person facts from the user are rewritten as `the user` facts (for
example, "my family is Knox" becomes "the user's family is Knox").
`short_term` keeps the newest **10** entries
(`NOVA_MAX_SHORT_TERM_MEMORIES`) and `general` keeps the newest **20**
(`NOVA_MAX_GENERAL_MEMORIES`); adding an entry past a category's cap drops the
oldest entry in that same category (also enforced when loading from disk).

Recall in chat uses `relevant_memories()` with stemming, synonym groups, and
fuzzy word-distance matching (typos like "espreso" still find "espresso").
When the user asks a recall question (for example "what do you remember about
my job?"), Nova searches all memories and fills spare slots with recent ones
and labels the prompt block as memory recall. In ordinary chat it injects up to
`NOVA_MAX_INJECTED_MEMORIES` (default 6) matching memories, topping up with up
to 3 recent general memories when matches are sparse. Greetings ("hi",
"hello") and short non-fact reactions ("exactly") are filtered out of recall,
and only clean fact-like strings can be stored via `[REMEMBER: ...]` tags.

Classification runs in two stages:

1. **Fast deterministic rules** handle obvious cases instantly. Explicit
   `remember ...` requests, personal details, preferences, routines, and
   short-term plans are saved with keyword-based categories. Questions, direct
   commands/requests (such as "write a poem...", "draw...", "tell me..."), pure
   reactions ("that was really good", "exactly", "lol"), score-only messages
   ("10/10"), and insults are skipped so they do not become junk memories.
2. **Decision model fallback** reviews only remaining ambiguous messages in the
   background. A category returned by the model is trusted only when the text
   has matching keyword evidence for that category; otherwise it falls back to
   `general`. This prevents ambiguous memories from being dumped into
   `personal`, and keyword signals always take priority.

Examples: "my name is Tyler" and "i have two brothers" become `personal`, "i
like tea" becomes `preferences`, "i go to the gym every morning" becomes
`routine`, and "i would like pizza tonight" becomes `short_term`. Messages like
"write a poem about sonic" are not saved.

#### `server.remember(text, category=None)`

Saves a memory. If `category` is omitted, Nova chooses one automatically.
Returns `True` if saved, or `False` if the text was empty or a duplicate.

```python
server.remember("My name is Tyler", "personal")
server.remember("I like espresso")          # auto-classified as preferences
```

#### `server.get_memories()`

Returns all saved memories as a list:

```python
for memory in server.get_memories():
    print(memory["category"], memory["text"])
```

#### `server.forget(text)`

Deletes the matching memory. Returns `True` if something was deleted.

```python
server.forget("I like espresso")
```

#### `server.find_memories(query, limit=6)`

Returns saved memories matching `query` using the same fuzzy word and synonym
matching as chat recall, but **without** padding results with unrelated recent
memories (`include_recent=False`).

```python
matches = server.find_memories("espresso")
```

---

### Mood

Mood is a whole number from **-5** (mad) to **+5** (happy) and is saved in
`Code/mood.json`. Clear insults and praise change it automatically during chat
using fast keyword rules (`-2..+2` per message, clamped to `-5..+5`). Score-style
praise like `10/10` or `100/100` counts as strong praise.

If the keyword rules return no change, Nova asks the decision model in the
background to classify the message as positive, negative, or neutral and adjusts
mood when appropriate. Background jobs increment `pending_updates`; the web page
polls `/api/mood` until the update finishes. Each chat request includes a
bracketed current-mood line, and the system prompt lets Nova describe its mood
naturally when asked while avoiding reading the bracketed number/label verbatim.

#### `server.get_mood()`

Returns the current mood number.

#### `server.set_mood(value)`

Sets mood to `value`, clamped to `-5..+5`, and saves it.

```python
server.set_mood(3)   # happy
```

#### `server.change_mood(delta)`

Nudges mood by `-2..+2` and saves it.

```python
server.change_mood(-1)
```

---

### System Prompt and State

#### `server.get_system_prompt()`

Returns the current system prompt text (from `Code/prompts/system_prompt.txt`).

#### `server.set_system_prompt(text)`

Saves a new system prompt to `Code/prompts/system_prompt.txt` and starts a fresh
conversation.

```python
server.set_system_prompt("You are Nova, a helpful workshop companion.")
```

#### `server.get_state()`

Returns the same data the web page uses: model names, prompt, history, mood,
and pending memory jobs.

---

### Piper (text-to-speech)

Before synthesis, `clean_text_for_speech()` strips mood tags (such as `[+2/5]` or
bracketed mood labels) and markdown formatting characters (`*`, `_`, `#`,
backticks, `~`) so Piper does not pronounce them. WAV headers are written by
Piper at the voice's real sample rate (commonly 22050 Hz mono 16-bit); Nova does
not hardcode a sample rate.

**Playback and barge-in (`Code/nova/tts.py`):**

- Playback uses Win32 **`waveOut*`** (`waveOutOpen`/`waveOutPrepareHeader`/
  `waveOutWrite`/`waveOutReset`/`waveOutClose` via `ctypes`), not `winsound`.
  `stop_speaking()` calls `waveOutReset` on the active handle, cutting sound off
  in ~15 ms from another thread and cancelling any utterances still waiting
  for the speech lock. (Both `winsound.PlaySound(None, 0)` and MCI `stop` were
  measured blocking for seconds on this audio stack.)
- All speech calls share `_speak_lock`, so concurrent `Piper_speak()` calls
  never play over each other; they either run sequentially or are skipped if a
  `stop_speaking()` happened while they were queued.
- Playback waits for `WHDR_DONE` with a bounded deadline of clip duration + 6s
  grace. If Windows has no working speaker consuming audio (disconnected/stalled
  endpoint), Nova logs a speaker warning and releases the lock instead of
  hanging forever. Temporary WAVs (when `output_path` is not given) are always
  deleted in `finally`.

#### `server.Piper_start()`

Loads the Piper voice model now instead of on first use. Returns `True` when
ready.

```python
server.Piper_start()
```

#### `server.Piper_speak(text, output_path=None, play=True)`

Speaks text out loud using Piper.

- `output_path` — optional `.wav` path to keep the audio file
- `play=False` — create the WAV file without playing it

```python
server.Piper_speak("Hello, I am Nova.")

# Save a file instead of playing it:
server.Piper_speak("Testing one two three", "test.wav", play=False)
```

Returns the `Path` to the WAV file if `output_path` was given (also when
`play=False` or when a queued playback was cancelled), otherwise `None`
(temporary playback files are deleted after playback). Returns `None` if text
was empty after cleaning or speech was cancelled while waiting for its turn.

#### `server.Piper_save(text, output_path="speech.wav")`

Creates a WAV file from text without playing it. Returns the `Path`.

```python
server.Piper_save("Saved audio", "output.wav")
```

#### `server.Piper_play(path)`

Plays an existing WAV file through the speakers using `waveOut*`, serialized
with other speech. Returns `True` when playback ran, `False` on failure or if
cancelled.

```python
server.Piper_play("output.wav")
```

#### `server.Piper_stop_speaking()`

Stops currently playing Piper audio immediately (via `waveOutReset` on the
active handle) and cancels queued speech requests so lines waiting on
`_speak_lock` do not start speaking. Safe to call from another thread and from
HTTP handlers. Lowercase alias: `piper_stop_speaking`. Triggered over HTTP by
`POST /api/voice/stop` and by `POST /api/voice/mic` with `{"recording": true}`
or `{"cancel": true}`.

```python
server.Piper_stop_speaking()
```

---

### Whisper (speech-to-text)

Microphone recording in `Code/nova/stt.py` uses native Win32 **`waveIn*`** capture
(`waveInOpen`, 12 buffers of 50 ms PCM, `waveInStart`/`waveInStop`/`waveInReset`/
`waveInClose`) through `ctypes` — no MCI, no extra Python audio packages. Key
behaviors:

- **Format negotiation and device fallback:** tries 16-bit PCM candidates in
  order `(16000 Hz, 1 ch)`, `(44100 Hz, 1 ch)`, `(44100 Hz, 2 ch)`,
  `(48000 Hz, 1 ch)`, `(48000 Hz, 2 ch)` via `waveInOpen` (letting the Windows
  wave mapper convert rates when needed). If a specifically selected device
  fails on all candidates, it retries the Windows default input (`WAVE_MAPPER`)
  before raising a `RuntimeError` listing the format errors and suggesting
  closing other apps, disabling exclusive mode, or changing `NOVA_MIC_DEVICE`.
- **Clean mono 16 kHz signal:** stereo/multi-channel blocks pick the channel
  with the strongest per-block RMS (instead of averaging, which can cause phase
  cancellation on laptop mic arrays). Non-16 kHz audio is resampled to 16 kHz
  (integer-ratio averaging decimation such as 48k→16k, linear interpolation
  otherwise).
- **Normalization and dead-mic detection (`_normalize_for_whisper`):** removes
  DC offset, then checks overall peak. Below `0.0004` (fewer than ~13 of 32768
  LSBs) the mic is treated as digitally silent and recording raises a
  `RuntimeError` with Windows Sound > Input instructions (never sent to Whisper).
  Otherwise speech RMS (mean of the loudest 20% of 50 ms frames) is boosted
  toward `0.12` with gain up to **80x** (`min(80, max(1, 0.12 / speech_rms))`),
  peak-limited to `0.92` and clipped to `[-0.98, 0.98]`. Recordings shorter than
  0.1 s are also rejected with a `RuntimeError`.
- **Only one server recording at a time** (`_record_lock`, non-blocking):
  overlapping calls raise `RuntimeError("The microphone is already recording...")`,
  which `/api/voice/listen` maps to **HTTP 409**.
- **Cooperative cancellation:** `cancel_recording()` sets `_cancel_event`; the
  capture loop notices on the next 50 ms block and exits cleanly, `record_audio`
  checks the flag before writing and raises `RuntimeError("Microphone recording
  was cancelled.")` **without writing any WAV file**, and `_record_lock` is always
  released in `finally`. `waveInStop`/`waveInReset`/`waveInUnprepareHeader`/
  `waveInClose` run in `finally` in every case.
- **File transcription (`transcribe()`):** reads WAV directly (non-WAV files are
  converted with `ffmpeg` if installed into a temp WAV deleted in `finally`),
  drops clips shorter than 0.05 s, removes DC offset, returns `""` immediately if
  `peak < 0.0004` (pure-silence short-circuit, no exception), and boosts quiet
  clips (gain up to 50x, peak-limited) before running faster-whisper with:
  - Silero `vad_filter=True` with `vad_parameters={"threshold": 0.5, "min_silence_duration_ms": 350, "speech_pad_ms": 250}` (automatically retries once with `vad_filter=False` if the VAD pass raises);
  - `language=config.WHISPER_LANGUAGE` (`"en"` by default; `"auto"` or `""` → `None` auto-detect), `task="transcribe"`, `beam_size=5`, `condition_on_previous_text=False`, `no_speech_threshold=0.6`, `log_prob_threshold=-1.0`, `compression_ratio_threshold=2.4`, and `initial_prompt` from `NOVA_WHISPER_PROMPT` (empty → `None`);
  - segment checks (`no_speech_prob > 0.8` and `avg_logprob < -0.8` skipped on the VAD pass) and `_is_valid_transcript` filtering: punctuation-only output, known Whisper credit/outro hallucinations (`"thanks for watching"`, `"please subscribe"`, `"subtitles by"`, etc.), and single-word loops of 4+ identical words (`"you you you you"`).
- Model loading is lazy, thread-safe, and cached; transcription calls are
  serialized with `_transcribe_lock` so two tabs cannot run Whisper concurrently.

#### `server.Whisper_start()`

Loads the faster-whisper model now instead of on first use. Returns `True` when
ready.

```python
server.Whisper_start()
```

#### `server.Whisper_record(output_path=None, seconds=5, device=None, vad=False)`

Records into a 16 kHz mono 16-bit WAV file and returns its `Path` (`str` passed
in returns a `Path` object pointing to that file). By default it records a
**fixed** `seconds` duration (`vad=False`). Pass `vad=True` for voice-activated
start/stop.

`device` may be a `waveIn` index (int or numeric string), a case-insensitive
name substring, or `None` for the configured device (`NOVA_MIC_DEVICE`, falling
back to Windows default input). With no `output_path`, saves to
`Code/recordings/recording.wav` (overwritten each call). Raises `RuntimeError`
on overlap, cancellation, no speech within `start_timeout` (when `vad=True`),
dead-mic near-silence (`peak < 0.0004`), or a too-short recording.

```python
path = server.Whisper_record(seconds=8)
path = server.Whisper_record(device="USB", vad=True)
```

#### `server.Whisper_transcribe(audio_path, language=None)`

Transcribes an existing audio file to text with faster-whisper and returns a
string (`""` when nothing was recognized). `language` overrides the configured
language for this call (`"en"`, `"fr"`, `"auto"`, etc.).

```python
text = server.Whisper_transcribe("voice_note.wav")
text = server.Whisper_transcribe("clip.wav", language="auto")
```

WAV files are read directly via Python's `wave` module (8/16/24/32-bit integer
PCM; picks the highest-RMS channel on multi-channel WAVs and resamples to
16 kHz). Non-`.wav` files are converted with `ffmpeg` (`-ar 16000 -ac 1
-c:a pcm_s16le` into a temp WAV deleted in `finally`); if `ffmpeg` is not on
`PATH` (or conversion fails), `transcribe` raises `RuntimeError`. Missing input
files raise `FileNotFoundError`.

#### `server.Whisper_listen(audio_path=None, seconds=5, device=None, vad=True, max_seconds=None, silence_seconds=None, start_timeout=None)`

Records from the microphone and returns recognized text (or transcribes
`audio_path` when given, in which case the recording parameters are ignored).

With `vad=True` (the default for `Whisper_listen`), recording:

- keeps ~350 ms of pre-roll so the first syllable is not clipped;
- tracks a slow ambient noise floor and triggers on 3 blocks (~150 ms) of sound
  above `max(0.0012, min(0.03, noise_rms * 2.8))`;
- stops after `silence_seconds` of silence below the hysteresis threshold
  (`max(0.0012, min(0.03, noise_rms * 2.2)) * 0.85`), where `silence_seconds`
  defaults to `NOVA_MIC_SILENCE_SECONDS` (1.2s, minimum 0.4s), capped at
  `max_seconds` (`NOVA_MIC_MAX_SECONDS` = 20s, minimum 1s);
- raises `RuntimeError` ("No speech detected from the microphone...") if no
  speech begins within `start_timeout` (`NOVA_MIC_START_TIMEOUT` = 8s,
  minimum 1s). It returns `""` only when a recording succeeded (non-silent)
  but Whisper found no valid speech after filtering.

When `audio_path` is not given, `Whisper_listen` records to a temporary WAV file
and deletes it in `finally` (whether transcription succeeds or fails). Pass
`vad=False` to record a fixed `seconds` duration.

```python
text = server.Whisper_listen("question.wav")   # transcribe an existing file
text = server.Whisper_listen()                 # voice-activated mic capture
text = server.Whisper_listen(silence_seconds=1.5, max_seconds=15)
```

`server.listen(audio_path=None, seconds=5)` is the lowercase shortcut to
`stt.listen()` (also defaults to `vad=True` when recording from the mic; note it
takes only `audio_path` and `seconds`, not the extended VAD keyword arguments).

#### `server.Whisper_list_microphones()`

Returns a list of `waveIn` input devices as dictionaries:
`[{"index": 0, "name": "Microphone Array (...)", "channels": 2}, ...]`.

#### `server.Whisper_set_mic_device(device=None)`

Sets the default PC microphone for server-side recordings (`config.MIC_DEVICE`).
`device` can be an integer index, numeric string, name substring, or `None` /
`"default"` / `"auto"` / `""` to use Windows default input. Returns `True` on
success and raises `ValueError` if the device is not found.

#### `server.Whisper_cancel_recording()`

Requests cancellation of any server-side microphone recording currently in
progress (also sets `stt._cancel_event` via `stt.cancel_recording()`). In-progress
`Whisper_listen` calls raise `RuntimeError("Microphone recording was cancelled.")`
with no partial WAV written; `/api/voice/listen` translates any exception
containing `"cancelled"` to `{"ok": true, "text": "", "empty": true, "cancelled": true}`.

#### `server.Whisper_mic_status()`

Returns a diagnostic dictionary (also returned with `"ok": True` by
`GET /api/voice/mic` and `POST /api/voice/mic`):

- `recording` (`bool`) — server-side `waveIn` capture in progress
- `browser_mic_active` (`bool`) — a browser tab reported it is recording
- `mic_active` (`bool`) — `recording or browser_mic_active` (true whenever *any*
  mic is live; automatic blurts and non-forced `/api/voice/speak` defer to this)
- `speaking_tts` (`bool`) — Piper speech currently holds `_speak_lock`
- `devices` (`list`) — `Whisper_list_microphones()` result
- `audio` (`dict`) — read-only Windows Core Audio default endpoint levels:
  `{"render": {"volume": 0.0-1.0, "muted": bool}, "capture": {...}}` (either key
  omitted if unavailable; volume is `None` only if the volume query failed).
  Nova only **reads** these values and never changes Windows volume or mute.
- `configured_device`, `whisper_model`, `model_loaded`, `language`

Browser tabs report activity with `POST /api/voice/mic {"recording": true}` when
recording starts and `{"recording": false}` when it ends/cancels (also sent on
`pagehide` with `keepalive: true`). The server additionally applies a **45 s
time-to-live** to `browser_mic_active` as a crash/close safety net (browser
recordings themselves cap at 20 s), so a closed or crashed tab can never leave
`mic_active` stuck on forever.

---

### Voice chat

#### `server.listen_and_reply(audio_path=None, seconds=5, talk_back=True)`

Full voice turn: transcribe speech (from `audio_path` if given, otherwise a
voice-activated mic recording via `listen()`), ask Nova with `Ollama_chat()`,
optionally speak the reply with `Piper_speak()`, and return `(user_text, reply_text)`.
Returns `("", "")` if nothing was heard.

```python
heard, reply = server.listen_and_reply("question.wav", talk_back=False)
heard, reply = server.listen_and_reply()       # live mic -> chat -> speech
```

In the **web interface** (`Code/static/app.js`):

- Click **MIC** to start recording. Starting a recording calls
  `stopSpeakingLocal()`, which increments `speechGeneration`, clears
  `pendingBlurts`, and fires `POST /api/voice/stop` — cutting off Nova mid-word
  via `Piper_stop_speaking()` and dropping queued browser speech items.
- **Source picker (`#micSourceSelect`):** options are `MIC: AUTO` (`auto`),
  `MIC: BROWSER` (`browser`), `MIC: PC DEFAULT` (`pc`), and one
  `PC: <name>` entry per detected `waveIn` device (`pc:<index>`), persisted in
  `localStorage` under `nova.micSource`. On page load `initMicStatus()` also
  clears any stale `browser_mic_active` flag left by a previous page and
  populates the dropdown from `GET /api/voice/mic` data.
- **Browser microphone (default on `localhost`/`127.0.0.1` or HTTPS):**
  `getUserMedia` → Web Audio `ScriptProcessorNode` capture on an `AudioContext`
  created with `sinkId: {type: "none"}` (constructor option, then `ctx.setSinkId`
  fallback; so Web Audio's clock never stalls when Windows has no working
  speaker output) → 7 kHz lowpass + linear resampling to 16 kHz 16-bit WAV in JS
  → `POST /api/voice/transcribe`. Includes a live level meter (`#micMeterFill`),
  VAD (8s speech start timeout, 1.4s silence stop once speech starts, 20s max,
  minimum 0.3s of audio), a 2.5s `totalSamples === 0` watchdog (`graphTimer`)
  that rejects so `runMicFlow` falls back to the PC mic if audio callbacks
  freeze, and **Cancel** button / **Esc** to abort without uploading or sending.
  Clicking **STOP** (second MIC click) finishes recording immediately and
  transcribes/sends what was captured.
- **PC microphone path:** chosen automatically over insecure plain-LAN HTTP
  (`!canBrowserMic`), or manually via `MIC: PC DEFAULT` / `PC: <name>` options.
  Uses `POST /api/voice/listen` with `{seconds: 20, vad: true, max_seconds: 20, silence_seconds: 1.2, start_timeout: 8}` (plus `device` for `pc:<index>`).
  Recording stops and sends automatically after a 1.2s pause. In PC mic mode
  **both** the second MIC click (**STOP**) and **Cancel**/**Esc** post
  `{"cancel": true}` to `/api/voice/mic` and discard the recording without
  sending (`cancelled` responses are treated as clean cancels). Note: selecting
  `MIC: BROWSER` on an insecure context still falls back to PC mic because
  `getUserMedia` is blocked there.
- **Fallback note:** if a browser mic attempt fails with a non-cancel error
  (permission denied, graph stall watchdog, etc.), `runMicFlow` tries PC mic
  capture automatically and posts an assistant note `"Using the PC microphone
  for this recording."` in chat. If the PC mic also fails, both error messages
  are shown together.
- **Transcription → chat:** non-empty transcripts are placed in the input box
  and sent with `sendMessage()` automatically. `no-speech` and `empty` results
  show a friendly assistant hint (`error: true` styling) and never trigger a
  `/api/chat` call. The `finally` block always resets `recording`, `micSession`,
  `reportBrowserMic(false)`, and the MIC button UI.
- **Voice output:** toggle **VOICE: ON/OFF** to speak replies and blurts with
  Piper (turning VOICE off calls `stopSpeakingLocal()`). Browser-side
  `speechChain` serializes `/api/voice/speak` calls, and `speechGeneration`
  skips anything queued before a MIC barge-in or VOICE-off, or while `recording`
  is true. `/api/voice/speak` is also skipped server-side while `mic_active` is
  true (returns `{"ok": true, "skipped": true, "reason": "mic active"}` unless
  `force: true`).
- The VOICE button gains a `speaker-warning` highlight and explanatory tooltip
  on page load when `GET /api/voice/mic` reports `audio.render.muted` or
  `audio.render.volume === 0`.
- **Terminal (`Code/main.py --chat`):** loads Ollama, Whisper, and Piper at
  startup. Type `v`, `/v`, `mic`, `voice`, or `/voice` at the `You:` prompt (or
  trigger the `Mic_pressed()` flag) to run `Whisper_listen(vad=True)`; speak
  the reply with `Piper_speak` for both typed and spoken turns. Type `quit`,
  `exit`, or `q` (or Ctrl+C / EOF) to exit. Blank lines, empty transcriptions,
  and mic `RuntimeError`s print a hint and keep the loop running. On exit its
  `finally` block calls `Piper_stop_speaking()` and `Ollama_stop()`.

---

### Camera (webcam)

Implemented in `Code/nova/camera.py` and wrapped by `server.py`. Uses OpenCV
(`cv2`), imported lazily so Nova runs even when OpenCV or a webcam is missing.
Captures use DirectShow (`CAP_DSHOW`) on Windows with automatic fallback to the
default backend, and reuse a single shared camera handle protected by a lock.

**Storage policy:**
- **RAM-only by default in chat and UI:** `Camera_capture_base64()`, browser
  canvas snapshots, **PC SNAP** (`POST /api/camera/capture` without `save`),
  and blurt camera peeks never write files to disk.
- **Explicit saves auto-delete:** `Camera_capture()` and `POST /api/camera/save`
  write files, and `_cleanup_captures()` automatically deletes `capture-*`
  `.jpg`/`.jpeg`/`.png` files in `Code/captures/` older than
  `NOVA_CAPTURE_MAX_AGE` (default 3600s; `0` disables age deletion) or beyond the
  newest `NOVA_CAPTURE_KEEP` files by modification time (default 20; oldest
  deleted first). Custom file names (anything not matching `capture-*` with an
  image extension) are **never** touched. `_cleanup_captures()` runs on
  `Camera_start()`, `Camera_capture()`, `Camera_save_data()`, on startup, on
  `Camera_cleanup()`, and at most once per minute inside `Camera_status()` so
  saved `capture-*` photos expire even while Nova sits idle.

#### `server.Camera_start(index=None)`

Opens the webcam immediately and reads 5 warm-up frames to let auto-exposure
settle, and runs `_cleanup_captures()`. Returns `True` on success; raises
`RuntimeError` if OpenCV is not installed or no camera can be opened (`CAP_DSHOW`
tried first on Windows, then OpenCV's default backend). `index` defaults to
`NOVA_CAMERA_INDEX` (`0`). Lowercase alias: `server.camera_start`.

#### `server.Camera_capture_base64(index=None)`

Takes one photo in memory (encoded as JPEG quality 90 via
`Camera_capture_jpeg_bytes`) and returns it as a base64 string. **Writes nothing
to disk.** This is what chat attachments, the web UI's PC SNAP, and camera
blurts use. Lowercase alias: `server.camera_capture_base64`.

```python
b64 = server.Camera_capture_base64()
reply = server.Ollama_chat("What do you see?", images=[b64])
```

#### `server.Camera_capture(output_path=None, index=None)`

Explicitly saves a photo to disk and returns its `Path` (running
`_cleanup_captures()` afterwards).

- `output_path`: Optional `.jpg`/`.jpeg`/`.png` path. Defaults to a timestamped
  `capture-YYYYMMDD-HHMMSS-mmm.jpg` in `Code/captures/`. Custom names are not
  managed by auto-delete.
- `index`: Optional camera index overriding `NOVA_CAMERA_INDEX` for this call.

Lowercase alias: `server.camera_capture`.

```python
path = server.Camera_capture()                  # auto-deleted capture-*.jpg
custom = server.Camera_capture("my_tool.jpg")   # custom name: never auto-deleted
```

#### `server.Camera_cleanup()`

Runs the retention cleanup over `Code/captures/` immediately (deleting expired
or excess `capture-*` image files only) and returns `True`. Lowercase alias:
`server.camera_cleanup`. Cleanup also runs automatically on `Camera_start()`,
after `Camera_capture`/`Camera_save_data`, and at most once per minute in
`Camera_status()`.

#### `server.Camera_stop()`

Releases the webcam so other applications can use it and returns `True`. Also
called automatically on process exit (`atexit`) and by the `camera` plug-in
module's `stop()`. Lowercase alias: `server.camera_stop`.

#### `server.Camera_status()`

Returns `{"opencv_installed": bool, "opened": bool, "available": bool, "index": int}`
(`available` equals `opened`, i.e. an OpenCV handle is currently open on that
index). Also runs the periodic once-a-minute `capture-*` cleanup sweep. Lowercase
alias: `server.camera_status`. Served by `GET /api/camera/status` with `"ok": true`.

#### Asking Nova about a photo

`server.Ollama_chat(text, images=[base64_jpeg])`, `server.Ollama_stream(...)`,
`server.chat(...)`, and `server.stream_chat(...)` all accept optional `images`
(list of up to 4 base64 JPEG/PNG strings or data URLs). Images are attached to
that turn's Ollama `user` message only; history and memory jobs use text only.

```python
import server

b64 = server.Camera_capture_base64()
reply = server.Ollama_chat("Describe what you see.", images=[b64])
```

If the configured `NOVA_MODEL` does not support image input, Nova yields/raises
an error explaining that a vision-capable `NOVA_MODEL` is needed.

#### Camera in the web interface

Click **CAM** to open the optical feed modal:

- **SNAPSHOT** grabs a frame from the browser camera preview into page memory
  (never calling `/api/camera/save` automatically). If browser camera access is
  unavailable (for example over plain HTTP on a LAN address, or permission
  denied), it automatically falls back to PC webcam capture.
- **PC SNAP** captures directly from the PC webcam via OpenCV
  (`POST /api/camera/capture` with `{}` → RAM-only base64 JPEG) and displays
  the in-memory preview.
- **RETAKE** discards the preview and returns to live video. **USE PHOTO**
  attaches the in-memory photo to the message input (shown as a thumbnail
  above the input box); press **TRANSMIT** to send it in `images` (empty text
  defaults to `"What do you see in this photo?"`). Neither step writes files.
- Saving to disk is only done explicitly via `POST /api/camera/save` (or
  `Camera_capture()` in Python).

---

### Blurts (spontaneous remarks)

Implemented in `Code/nova/blurt.py` (background daemon thread named `nova-blurt`)
and started by the `blurt` module declared explicitly in `Code/main.py`.

- **Cadence:** after `NOVA_BLURT_INTERVAL` seconds with no activity (default
  `180` = 3 minutes, minimum 5s at config load; `NOVA_BLURT_ENABLED` defaults to
  on, `NOVA_BLURT_CAMERA` defaults to on). Activity means a streaming chat
  reply, an active PC/browser microphone, or Piper speech playback; the idle
  countdown resets on activity and after each blurt finishes.
- **Isolation from conversation state (read-only context):** blurts call
  `ollama.stream_chat` directly (`_run_model`) rather than `backend` chat
  functions. They *read* `backend.get_system_prompt()`, the current mood label,
  and the last 4 messages from `backend.get_history()[-4:]` as context, but
  **never mutate** chat history, mood, or memories, and never write to disk.
  Text blurts pick randomly from 8 varied `TEXT_TRIGGERS` (never repeating the
  immediately previous trigger index) and include the last 5 blurt texts (out of
  the last 8 kept) in a "do not repeat" instruction.
- **Idle detection (automatic blurts only):** `backend` calls
  `blurt.note_chat_start()` and `blurt.note_chat_end()` around chat generation to
  maintain `_chat_active` and `_last_activity`; the loop also polls
  `stt.is_mic_active()` (PC `waveIn` or browser mic) and `tts.is_speaking()`
  once per second. Any activity resets `_last_activity`, and an automatic blurt
  runs only once the full interval has passed with no activity. Manual triggers
  (`server.Blurt_now()`, double-click on **BLURT**, or `{"trigger": true}` on
  `POST /api/blurt`) set `_manual_requested` and run on the next loop wake-up
  even when `enabled` is `False` (generation itself is serialized with
  `_gen_lock`).
- **Camera peeking (default on):** if `camera=True`, Nova captures a RAM-only
  frame with `camera.Camera_capture_base64()` and calls the model with
  `CAMERA_PROMPT` and `images` attached to the last message; on camera error,
  an empty result, or a text-only model rejection it logs a note and falls back
  to the chosen text trigger.
- **Cleaning and in-memory queue:** `_clean_blurt` strips leading bracketed mood
  tags, surrounding single/double quotes, a leading `"Nova:"` prefix, and runs
  `tts.clean_text_for_speech`. Non-empty results are appended to an in-memory
  list capped at `_MAX_QUEUE = 50` items with monotonically increasing integer
  `id` and fields `{"id", "text", "time", "manual"}`. Ollama failures set
  `last_error` and log `[Blurt] ...` is only printed for successful blurts.
- **Browser polling and controls:**
  - `GET /api/blurts?since=<last_id>` is polled every **5 s** by `pollBlurts()`.
    The very first poll uses `since=0`, adopts the server's `enabled` flag into
    `blurtEnabled` (saved to `localStorage` `nova.blurt`), updates the button,
    and sets `blurtLastId = last_id` without displaying old queued blurts.
  - Clicking **BLURT** flips `blurtEnabled` and POSTs `/api/blurt`
    (`syncBlurtSettings`). Double-clicking **BLURT** calls
    `syncBlurtSettings({trigger: true})` so one manual blurt runs immediately.
  - `flushBlurts()` returns early while `busy` (a reply is streaming) or
    `recording` (mic active), so blurts never interrupt a reply or mic session.
    Once idle, it renders each queued item with `addMessage("assistant", text, {tag: "NOVA · BLURT"})`
    and calls `speakReply(item.text)` when `voiceEnabled` is true.
  - `pendingBlurts` keeps all queued manual blurts plus at most the newest
    automatic blurt (only when `blurtEnabled` is true), capped at the last 3
    items total.

#### `server.Blurt_start(enabled=True)` / `server.Blurt_stop()`

`Blurt_start(enabled=True)` calls `blurt.Blurt_configure(enabled=enabled)` and
then `blurt.Blurt_start()` (which calls `ensure_thread()` and returns `True`).
So `Blurt_start(True)` enables automatic blurts, and `Blurt_start(False)` leaves
automatic blurts off while still ensuring the thread exists for manual triggers.
`Blurt_stop()` sets the stop/wake events, joins the thread (up to 2s timeout),
clears `_thread`, and returns `True`.

#### `server.Blurt_now()`

Wraps `blurt.Blurt_trigger_now()`: ensures the background thread exists, sets
`_manual_requested = True`, wakes the loop, and returns `True` immediately
without blocking on model generation.

#### `server.Blurt_configure(enabled=None, camera=None, interval=None)`

Updates any non-`None` settings (`enabled` and `camera` coerced with `bool()`).
`interval` is converted to `float` and must be between `5` and `3600` seconds
inclusive (`ValueError` otherwise). Reschedules `_next_deadline` from now, calls
`ensure_thread()` when `_state["enabled"]` is true (or `enabled is None`), wakes
the loop, and returns `Blurt_status()`.

#### `server.Blurt_status()`

Returns `{"enabled": bool, "interval": float, "camera": bool, "last_id": int, "running": bool, "last_error": str | None}`.

Lowercase aliases on `server.py` are `blurt_start`, `blurt_stop`, `blurt_now`,
`blurt_configure`, and `blurt_status`. There is no `server.Blurt_list` wrapper
on `server.py`; use `nova.blurt.Blurt_list(since=...)` (which returns
`{"ok": True, **Blurt_status(), "blurts": [...]}` for items with `id > since`)
or `GET /api/blurts?since=...` over HTTP. Over HTTP, `POST /api/blurt` calls
`backend.configure_blurt(data)` and returns `{"ok": True, ...Blurt_status()}`
(`400` if `interval` is invalid).

---

### Modules

#### `server.Module_start(module)`

Sets up and starts one module declared in `main.py` (for example
`server.Module_start(camera_module)`), calling `setup(backend)` then `start()`
when the module is enabled. Cleanly catches and logs startup errors. Returns
the module's status dictionary.

#### `server.Module_stop(module)`

Calls `stop()` on that module if it was started.

#### `server.Modules_list()`

Returns status dictionaries for all modules declared/started in `main.py`.

---

### Web Server

#### `server.Server_start()`

Prepares Nova for the web interface: loads saved state with `initialize()`,
creates the HTTP server, and prints the startup banner. Returns the web server
object.

#### `server.Server_serve(web_server)`

Runs the main web request loop until interrupted.

#### `server.Server_stop(web_server)`

Closes the web server.

#### `Code/main.py` — main program loop

Web mode (`python Code/main.py`) effectively runs:

```python
from nova.modules.blurt import MODULE as blurt_module
from nova.modules.camera import MODULE as camera_module

web_server = server.Server_start()
server.Ollama_start()
server.Module_start(camera_module)
server.Module_start(blurt_module)
server.Whisper_start()
server.Piper_start()
try:
    server.Server_serve(web_server)
except KeyboardInterrupt:
    print("\nShutting down.")
finally:
    server.Module_stop(blurt_module)
    server.Module_stop(camera_module)
    server.Server_stop(web_server)
    server.Ollama_stop()   # release chat/decision models from RAM
```

`Code/main.py` imports each module explicitly and starts/stops it individually
with Arduino-style `server.py` functions. The `--chat` flag
runs `chat_loop()` instead: it starts Ollama, Whisper, and Piper, loops on
`input("You: ")`, and in a `finally` block calls `Piper_stop_speaking()` and
`Ollama_stop()` so audio and models are cleaned up on exit.

#### `server.run()`

Starts `Code/main.py` from Python. This is what `Code/server.py` calls when
executed.

---

## Configuration

Set environment variables before starting Nova:

| Variable | Default | What it does |
| --- | --- | --- |
| `NOVA_MODEL` | `gemma4:e4b-it-qat` | Main Ollama chat model |
| `NOVA_DECISION_MODEL` | `qwen3.5:0.8b` | Small model for ambiguous memories and mood classification |
| `NOVA_HOST` | `127.0.0.1` | Web server address (`0.0.0.0` for LAN) |
| `NOVA_PORT` | `8765` | Web server port |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server URL |
| `NOVA_KEEP_ALIVE` | `-1` | Keep models loaded in RAM while Nova runs (`-1` = forever; overrides Ollama's `OLLAMA_KEEP_ALIVE`). Models unload automatically when Nova exits. |
| `NOVA_VOICE` | `voices/glados/glados_piper_medium.onnx` | Piper voice file |
| `NOVA_WHISPER_MODEL` | `base` | faster-whisper model size/name |
| `NOVA_WHISPER_DEVICE` | `cpu` | Whisper device |
| `NOVA_WHISPER_COMPUTE_TYPE` | `int8` | Whisper speed/memory mode |
| `NOVA_WHISPER_LANGUAGE` | `en` | Whisper language hint; `auto` or empty enables auto-detection (`config.WHISPER_LANGUAGE` becomes `None`) |
| `NOVA_WHISPER_PROMPT` | *(empty)* | Optional Whisper `initial_prompt` context hint (`config.WHISPER_INITIAL_PROMPT`); off by default to avoid prompt echo on quiet audio |
| `NOVA_MIC_DEVICE` | *(empty = Windows default)* | PC microphone index or name substring for server-side `waveIn` capture (`config.MIC_DEVICE`; numeric strings become `int`) |
| `NOVA_MIC_MAX_SECONDS` | `20` | Max duration of a voice-activated (`vad=True`) recording in seconds |
| `NOVA_MIC_SILENCE_SECONDS` | `1.2` | Silence after speech that ends a VAD recording in seconds (min 0.4 at capture time) |
| `NOVA_MIC_START_TIMEOUT` | `8` | Max seconds to wait for speech to start before raising a `RuntimeError` |
| `NOVA_CAMERA_INDEX` | `0` | Webcam device index used by OpenCV |
| `NOVA_CAPTURE_MAX_AGE` | `3600` | Max age in seconds for auto-deleting saved `capture-*` files in `Code/captures/` (`0` disables age-based deletion) |
| `NOVA_CAPTURE_KEEP` | `20` | Max number of `capture-*` files kept in `Code/captures/` (newest kept; `0` keeps none). Custom filenames are never auto-deleted |
| `NOVA_BLURT_ENABLED` | `1` | Start with automatic blurts enabled (`0`, `false`, `no` turn it off) |
| `NOVA_BLURT_INTERVAL` | `180` | Seconds between automatic blurts (~3 minutes; config minimum 5, runtime range 5–3600) |
| `NOVA_BLURT_CAMERA` | `0` | `1`/`true`/`yes` lets Nova peek at the webcam (RAM-only) before blurting, with text fallback |
| `NOVA_MAX_SHORT_TERM_MEMORIES` | `10` | Rolling cap on `short_term` memories (oldest in that category dropped first) |
| `NOVA_MAX_GENERAL_MEMORIES` | `20` | Rolling cap on `general` memories (oldest in that category dropped first) |
| `NOVA_MAX_INJECTED_MEMORIES` | `6` | Default maximum memories included in a chat prompt |

`_parse_keep_alive()` sends bare integers (`-1`, `0`, `3600`) as JSON numbers
and duration strings (`"5m"`, `"24h"`) as strings, matching Ollama's API.
Setting `NOVA_KEEP_ALIVE=0` unloads models after each request; leave it at `-1`
to keep them resident. Legacy `AIBOT_MODEL`, `AIBOT_HOST`, and `AIBOT_PORT`
variables are still accepted.

Large Piper voice model files are intentionally ignored by git. `.gitignore`
covers `voices/`, `*.onnx`, and `*.onnx.json`; keep local voices in `voices/` or
set `NOVA_VOICE` to a path outside version control.

Example (PowerShell):

```powershell
$env:NOVA_HOST="0.0.0.0"; $env:NOVA_WHISPER_MODEL="tiny.en"; .\.venv\Scripts\python.exe Code\main.py
```

---

## HTTP API

All routes are served by `Code/nova/html_server.py` on `NOVA_HOST:NOVA_PORT`.
JSON endpoints send `Content-Type: application/json`.

| Method | Path | Body / Result |
| --- | --- | --- |
| `GET` | `/` or `/index.html` | Web interface HTML |
| `GET` | `/style.css`, `/app.js` | Static assets |
| `GET` | `/api/state` | `model`, `decision_model`, `system_prompt`, `history`, `mood`, `mood_label`, `pending_updates` |
| `GET` | `/api/mood` | Current mood and label |
| `GET` | `/api/memories` | `memories` list and `categories` |
| `POST` | `/api/chat` | `{"message": "...", "images": ["<base64>", ...]}` (`images` optional, max 4 JPEG/PNG images or data URLs; `message` may be empty when images are present) → NDJSON lines `{"delta": "..."}` and a final `{"done": true}` |
| `POST` | `/api/mood` | `{"mood": 0}` or `{"delta": 1}` → updated mood payload |
| `POST` | `/api/reset` | `{}` → `{"ok": true}`; clears history only |
| `POST` | `/api/prompt` | `{"system_prompt": "..."}` → `{"ok": true}`; starts a new session |
| `POST` | `/api/memories` | `{"text": "...", "category": "..."}` → added flag, category, memory list |
| `POST` | `/api/memories/delete` | `{"text": "..."}` → deletion result |
| `POST` | `/api/voice/listen` | Record PC mic and transcribe. Body options: `seconds` (default 5, clamped 1–30, used when `vad` is false), `vad` (default `true`), `device` (index or name substring), `max_seconds` (default 20, clamped 2–60), `silence_seconds` (default 1.2), `start_timeout` (default 8). Returns `{"ok": true, "text": "...", "empty": bool}` (`empty: true` also carries `"cancelled": true` on cancellation), **409** if already recording (`{"error": ...}`), **503** on mic/Whisper failure (silence, start timeout, dead mic, device not found) |
| `POST` | `/api/voice/transcribe` | Transcribe an uploaded WAV: `{"audio": "<base64 or data:...;base64,... URL>", "language": "en"}` (`language` optional). Requires RIFF/WAVE header; base64 field max 24 MB (`413` above that), `400` on missing/invalid base64 or non-WAV bytes, `503` on recognition failure. Returns `{"ok": true, "text": "...", "empty": bool}`. Temp WAV always deleted in `finally` |
| `POST` | `/api/voice/stop` | `{}` → `{"ok": true}`; calls `Piper_stop_speaking()` immediately (cuts current playback and drops queued utterances) |
| `GET` | `/api/voice/mic` | Mic status: `{"ok": true, "recording": bool, "browser_mic_active": bool, "mic_active": bool, "speaking_tts": bool, "devices": [...], "audio": {"render": ..., "capture": ...}, "configured_device": ..., "whisper_model": ..., "model_loaded": bool, "language": ...}` |
| `POST` | `/api/voice/mic` | Configure mic or report browser mic state (combinable fields): `device` (index, name substring, or `null`/`"default"` → `400` if not found), `recording` (`true` sets browser mic active for 45s TTL and calls `Piper_stop_speaking()`; `false` clears it), `cancel` (`true` cancels server recording, clears browser mic flag, and stops speech). Returns `{"ok": true, ...Whisper_mic_status()}` |
| `POST` | `/api/voice/speak` | `{"text": "...", "force": false}` → speak with Piper, returns `{"ok": true}` (`400` on empty text, `503` on failure). While `mic_active` is true and `force` is falsy, returns `{"ok": true, "skipped": true, "reason": "mic active"}` without speaking |
| `GET` | `/api/blurts?since=<id>` | Returns blurts with `id > since` plus current status: `{"ok": true, "enabled": ..., "interval": ..., "camera": ..., "last_id": ..., "running": ..., "last_error": ..., "blurts": [{"id": ..., "text": "...", "time": ..., "manual": bool}]}` |
| `POST` | `/api/blurt` | Any of `{"enabled": true/false, "camera": true/false, "interval": 180, "trigger": true}` (`trigger: true` queues an immediate manual blurt first, even when disabling). Returns `{"ok": true, ...Blurt_status()}`; `400` if `interval` is not a number in 5–3600 |
| `GET` | `/api/camera/status` | `{"ok": true, "opencv_installed": bool, "opened": bool, "available": bool, "index": int}` |
| `POST` | `/api/camera/capture` | Optional `{"index": 0, "save": false}`. Default (`save` omitted/false) is **RAM-only**: returns `{"ok": true, "saved": false, "image": "<base64 JPEG>", "data_url": "data:image/jpeg;base64,...", "mime": "image/jpeg"}` with zero files written. With `{"save": true}` saves a `capture-*` file and returns `{"ok": true, "filename": ..., "url": "/captures/...", "path": ..., "saved": true}`. `503` on capture failure |
| `POST` | `/api/camera/save` | `{"image": "<base64 or data URL>"}` → explicitly saves a JPEG/PNG (magic-byte verified, max 15 MB decoded) to `Code/captures/capture-...` and returns `{"ok": true, "filename": ..., "url": "/captures/...", "path": ...}` (`400` on invalid/oversized/non-JPEG/PNG image). Saved `capture-*` files are subject to auto-clean |
| `GET` | `/captures/<filename>` | Serves a saved `capture-*` `.jpg`/`.jpeg`/`.png` image from `Code/captures/` (`404` for non-`capture-*` names, other extensions, or path traversal attempts) |

---

## Modules (Plug-ins)

Nova modules live in `Code/nova/modules/` and are declared explicitly in
`Code/main.py` (no automatic folder discovery). Files starting with `_` (for
example `_template.py`) are templates. To create a real module:

```powershell
Copy-Item Code\nova\modules\_template.py Code\nova\modules\my_module.py
```

Edit the new file, set `enabled = True`, import its `MODULE` in `Code/main.py`,
and start it there with `server.Module_start(my_module)` (stop it with
`server.Module_stop(my_module)`). A module looks like:

```python
from .base import NovaModule

class MyModule(NovaModule):
    name = "my_module"
    description = "What this module does."
    enabled = True

    def setup(self, app):
        self.app = app          # app is the Nova backend

    def start(self):
        self.started = True     # start threads/hardware here

    def stop(self):
        self.started = False    # stop threads/release hardware here

MODULE = MyModule()
```

Built-in modules declared in `main.py`:

- `camera.py` (`CameraModule`, `name = "camera"`, enabled by default) — starts
  the OpenCV webcam on startup via `camera.Camera_start()`. If OpenCV or a
  webcam is missing, it logs a warning and keeps Nova running (`started` is
  `False` and `status()["error"]` explains why).
  - `MODULE.capture_base64()` captures in RAM and returns base64 JPEG without
    writing a file.
  - `MODULE.capture(output_path=None)` or `MODULE.capture_frame(path)` saves a
    photo to disk (`capture-*` auto-clean rules apply).
  - `MODULE.status()` adds `available` and `error` (when present) to the base
    module fields; `stop()` releases the webcam via `camera.Camera_stop()`.
- `blurt.py` (`BlurtModule`, `name = "blurt"`, enabled by default) — starts the
  spontaneous blurt background thread (`blurt.Blurt_start()`) in `start()` and
  stops it (`blurt.Blurt_stop()`) in `stop()`.
  - `MODULE.blurt_now()` triggers an immediate manual blurt on the background
    thread.
  - `MODULE.status()` merges the base fields with `blurt.Blurt_status()`
    (`enabled`, `interval`, `camera`, `last_id`, `running`, `last_error`).

Available templates:

- `_template.py` — generic module
- `_template_piper_tts.py` — speaks replies using `nova.tts`
- `_template_whisper_stt.py` — hears audio using `nova.stt`
- `_template_camera.py` — starter for custom camera hardware (e.g. picamera2)

Modules can call `self.app.get_reply(text)` or
`self.app.stream_chat_response(text)` to talk to Nova.

---

## Examples

Ready-to-run scripts live in `Code/examples/`:

- `chat_example.py` — send one message with `Ollama_chat()`
- `arduino_style_example.py` — uses `Ollama_start()`, `Whisper_record()`,
  `Whisper_transcribe()`, `Ollama_chat()`, `Piper_speak()`, and `Ollama_stop()`
- `tts_example.py` — save spoken audio with `Piper_speak(..., play=False)`
- `stt_example.py` — transcribe a WAV file with `Whisper_transcribe()`
- `camera_example.py` — captures a RAM-only photo with `Camera_capture_base64()`
  (no file written by default). Pass `--save` to also write a `capture-*` file
  with `Camera_capture()`, or `--ask` to send the photo to Ollama as an image and
  speak the reply (requires a vision-capable `NOVA_MODEL`)
- `voice_chat_example.py` — audio input -> `Whisper_transcribe()` ->
  `Ollama_chat()` -> `Piper_speak()`

Run one from the project folder:

```powershell
.\.venv\Scripts\python.exe Code\examples\chat_example.py
.\.venv\Scripts\python.exe Code\examples\stt_example.py recording.wav
.\.venv\Scripts\python.exe Code\examples\tts_example.py
.\.venv\Scripts\python.exe Code\examples\camera_example.py
.\.venv\Scripts\python.exe Code\examples\camera_example.py --save --ask
.\.venv\Scripts\python.exe Code\examples\voice_chat_example.py question.wav
.\.venv\Scripts\python.exe Code\examples\arduino_style_example.py
```

---

## Troubleshooting

**Piper voice file not found**
Set `NOVA_VOICE` to the full path of your `.onnx` voice file (with its matching
`.onnx.json`), or put it at `voices/glados/glados_piper_medium.onnx`.

**Piper sounds glitchy or reads symbols aloud**
Mood tags and markdown characters are stripped before synthesis. If speech still
sounds wrong, verify the `.onnx` file has its matching `.onnx.json` beside it
and save a test WAV without playing it via
`server.Piper_save("Testing one two three", "test.wav")` (or
`server.Piper_speak("Testing one two three", output_path="test.wav", play=False)`).
Piper writes the WAV header at its own sample rate, so avoid converting it with
a tool that forces a mismatched rate.

**Nova speaks (or Piper runs) but you hear nothing / speaker playback times out**
Nova plays speech on the **PC speakers** with Win32 `waveOut*` (it does not use
browser `speechSynthesis`), so check Windows audio output on the machine running
Nova:

- Open Windows **Settings → System → Sound → Output**, pick an active speaker or
  headphone device, raise its volume above 0, and click **Unmute**. The web UI's
  VOICE button gets a `speaker-warning` highlight and tooltip on page load when
  the Windows default render endpoint reports `muted` or `volume === 0`
  (`GET /api/voice/mic` → `audio.render`).
- On the development PC, `Speaker (Realtek(R) Audio)` was muted at volume `0.0`
  with Realtek endpoints in non-active device states; `waveOut` buffers never
  completed (`WHDR_DONE` never set). Nova handles this without hanging: playback
  gives up after clip duration + 6 s and prints a speaker warning. Once speakers
  are connected/unmuted in Windows Sound settings, restart or retry speech.
- Playback calls `waveOutOpen` per utterance; if Windows reports no usable output
  device, Nova prints `Warning: no audio output device available (waveOutOpen
  error ...)` and skips playback cleanly.

**Camera capture fails or "Could not open camera N"**
Install `opencv-python` (`python -m pip install opencv-python`), make sure no
other app (Teams, Zoom, Windows Camera) has exclusive access to the webcam, allow
camera access for desktop apps in Windows **Settings → Privacy & security →
Camera**, and check `NOVA_CAMERA_INDEX` (try `1` if you have multiple cameras).
In a browser opened over `http://<lan-ip>:8765`, `getUserMedia` is blocked by the
browser — use **PC SNAP** instead (OpenCV on the server works fine over LAN HTTP)
or open `http://127.0.0.1:8765` on the PC.

**Nova replies that image processing failed**
`NOVA_MODEL` must support vision/image input to answer questions about photos
(for example a vision-capable Gemma/Qwen-VL model via `NOVA_MODEL`). Text-only
models can still be used for normal chat. Attached photos, **PC SNAP**, and blurt
peeks stay in RAM and are never written to disk; only explicit saves
(`Camera_capture()` / `POST /api/camera/save`) write `capture-*` files, and those
auto-delete.

**Microphone not working / "near-silent audio" / "No speech detected"**
Nova records on the server through native Windows **`waveIn*`** capture (or in the
browser via `getUserMedia` on `localhost`/`127.0.0.1`/HTTPS). Common causes and
fixes:

- Open Windows **Settings → Privacy & security → Microphone** and allow desktop
  apps (and browser apps) to access the microphone.
- Open **Sound settings → Input**, select the correct input device as the
  default, unmute it, and raise its input level (try 80–100, or enable
  **Microphone Boost** under *More sound settings*).
- Check hardware mute buttons/switches (many laptops and headsets have an LED
  mute key) and test the mic in Windows Voice Recorder.
- **Pick a specific mic in Nova:** use the UI `#micSourceSelect` dropdown
  (`MIC: PC DEFAULT` or `PC: <name>`), set `$env:NOVA_MIC_DEVICE="0"` (or a name
  substring like `"USB"`) before launch, or call
  `server.Whisper_set_mic_device(...)`. Use `server.Whisper_list_microphones()`
  and `GET /api/voice/mic` to see indices and names. If a chosen `waveIn` device
  fails to open in any format, Nova tries the Windows default input automatically.
- **Understand the error messages:**
  - `Microphone (...) returned near-silent audio (peak level ...)` (HTTP 503 from
    `/api/voice/listen`): the DC-removed peak was below `0.0004` (~13 of 32768
    LSBs) — essentially digital zero. Nova's gain boost (up to 80x for speech
    above that floor) never gets a chance because feeding pure dither to Whisper
    only produces hallucinations. Try another mic or raise Windows gain/Boost.
    On the development PC, `Microphone Array (AMD Audio Device)` outputs only
    `-1/0/+1` dither (peak ~3e-5) despite 82% unmuted volume — a driver,
    hardware mute, or noise-gate condition, not a WAV/Whisper bug.
  - `No speech detected from the microphone (heard only background silence for
    8s)` (HTTP 503): the mic *is* producing signal above the digital floor, but
    nothing crossed the VAD speech threshold within `NOVA_MIC_START_TIMEOUT`
    (default 8s). Speak louder/closer or raise Windows input volume. (For pure
    silence in *uploaded* files or browser WAVs, `transcribe()` returns `""` →
    `{"ok": true, "empty": true}` without error.)
  - HTTP 409 (`The microphone is already recording another request`): only one
    server `waveIn` recording can run at once. Wait for the current one to end,
    or POST `/api/voice/mic` with `{"cancel": true}` first.
- **Watch the browser meter bar:** when using the browser mic, the live bar
  (`#micMeterFill`) shows whether sound is reaching the browser at all. If the
  bar moves but transcription is wrong, check `NOVA_WHISPER_LANGUAGE` (English
  `"en"` by default; set `auto` for other languages). If browser capture fails
  or stalls (e.g. over insecure HTTP), Nova automatically falls back to the PC
  mic.

**Browser MIC freezes or falls back to PC mic over LAN**
Open Nova via `http://127.0.0.1:8765` or `http://localhost:8765` (or HTTPS) for
browser `getUserMedia` mic access; plain `http://<lan-ip>:8765` is not a secure
context in Chromium/Edge and disables `getUserMedia`. On `localhost`, if a
browser/driver stalls Web Audio callbacks, Nova's null-sink `AudioContext` plus
the 2.5s watchdog recovers by switching that recording to the PC mic and
printing `"Using the PC microphone for this recording."` in chat.

**Model unloads between messages**
Check `NOVA_KEEP_ALIVE`. Nova sends `-1` by default to override Ollama's
`OLLAMA_KEEP_ALIVE`. If Ollama was killed or restarted, run `server.Ollama_start()`
again.

**Mood does not change after a message**
Fast keyword changes apply immediately. Subtle messages (for example "you are my
favorite robot") are classified in a background job; the web UI polls
`/api/mood` while `pending_updates > 0`. If nothing changes, confirm Ollama is
running and the decision model is installed (`ollama pull qwen3.5:0.8b`). Check
that the message is not neutral or a question, which intentionally leaves mood
unchanged.

**Nova will not mention its mood**
The system prompt controls this. The default prompt allows Nova to describe how
it feels naturally in character when asked, without reading the bracketed
number/label verbatim. If you edited `Code/prompts/system_prompt.txt`, make sure
it does not forbid mentioning mood; restart Nova or re-save the prompt in the UI.

**Decision model returns empty or invalid JSON**
`qwen3.5` is reasoning-capable and may put its reasoning in a separate `thinking`
field. Nova's `ask_json_model()` passes `think=False` so JSON appears in
`content`. If you write a custom Ollama call, include `think=False` and
`format="json"` for decision-model requests. You can also reset the model with
`ollama pull qwen3.5:0.8b` if a download was interrupted.

**Memories are missing or saved in the wrong category**
Clear facts save immediately through keyword rules; ambiguous messages go to the
decision model in the background. Commands ("write a poem..."), questions,
reactions ("that was really good"), score-only messages ("10/10"), and insults
are intentionally skipped. A model-provided category is only accepted when the
text has matching keyword evidence; otherwise it falls back to `general`. To
force a category, add the memory in the UI or call
`server.remember("...", "personal")`.

**Models still loaded after Nova was force-closed**
A hard kill (Task Manager *End task*) bypasses Python's exit cleanup. Unload
manually:

```powershell
ollama stop gemma4:e4b-it-qat
ollama stop qwen3.5:0.8b
```

**Whisper first run is slow**
The first transcription downloads the Whisper model. After that it is cached.
For a faster/smaller model use:

```powershell
$env:NOVA_WHISPER_MODEL="tiny.en"; .\.venv\Scripts\python.exe Code\main.py
```

**Ollama connection error**
Make sure Ollama is running and the models are pulled:

```powershell
ollama pull gemma4:e4b-it-qat
ollama pull qwen3.5:0.8b
```
