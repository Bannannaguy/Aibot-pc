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
server.Whisper_record()           # record 5 seconds -> returns WAV path
server.Whisper_record(seconds=8)  # record 8 seconds
server.Whisper_transcribe(path)   # audio file -> text
server.Whisper_listen()           # record + transcribe in one call

# Piper (text-to-speech)
server.Piper_start()              # load Piper voice now
server.Piper_speak("hello")       # say it out loud
server.Piper_save("hello", "out.wav")  # save WAV without playing
server.Piper_play("out.wav")      # play an existing WAV

# Camera (webcam via OpenCV)
server.Camera_start()             # open webcam now -> True
server.Camera_capture()           # take photo -> Path in Code/captures/
server.Camera_capture("shot.jpg") # take photo to a specific file
server.Camera_status()            # dict: opencv_installed, opened, available, index
server.Camera_stop()              # release webcam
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
    tts.py             <-- Piper text-to-speech + winsound playback
    stt.py             <-- Whisper speech-to-text + Windows MCI recording
    camera.py          <-- OpenCV webcam capture and image helpers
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

Memories have five categories: `short_term`, `personal`, `preferences`,
`routine`, and `general`. Short-term memories keep the newest 10 entries.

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

Returns saved memories whose keywords match the query.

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

Returns the WAV path if `output_path` was given, otherwise `None`.

#### `server.Piper_save(text, output_path="speech.wav")`

Creates a WAV file from text without playing it.

```python
server.Piper_save("Saved audio", "output.wav")
```

#### `server.Piper_play(path)`

Plays an existing WAV file using the built-in Windows `winsound` player.

```python
server.Piper_play("output.wav")
```

---

### Whisper (speech-to-text)

#### `server.Whisper_start()`

Loads the faster-whisper model now instead of on first use. Returns `True` when
ready.

```python
server.Whisper_start()
```

#### `server.Whisper_record(output_path=None, seconds=5)`

Records from the default Windows microphone into a 16 kHz mono 16-bit WAV file
using the built-in Windows MCI API (`winmm.dll`). No extra Python audio package
is required.

The recorder opens a unique MCI alias per recording, requests the complete PCM
format (`bitspersample 16 samplespersec 16000 channels 1 bytespersec 32000
alignment 2`), removes any old output file, and saves with a double-quoted
absolute path. After saving it checks the WAV for sound: if the peak sample is
below `0.001`, it raises a clear "microphone captured only silence" error
instead of transcribing silence.

With no `output_path`, it saves to `Code/recordings/recording.wav` and returns
the path.

```python
path = server.Whisper_record(seconds=8)
```

#### `server.Whisper_transcribe(audio_path)`

Transcribes an existing audio file to text using faster-whisper.

```python
text = server.Whisper_transcribe("voice_note.wav")
print(text)
```

WAV files are read directly. Other formats are converted with `ffmpeg` if it is
installed.

#### `server.Whisper_listen(audio_path=None, seconds=5)`

Records from the microphone (or uses the given audio file) and returns the
recognized text.

```python
text = server.Whisper_listen("question.wav")
text = server.Whisper_listen()             # record 5 seconds from the mic
text = server.Whisper_listen(seconds=8)    # record 8 seconds
```

---

### Voice chat

#### `server.listen_and_reply(audio_path=None, seconds=5, talk_back=True)`

Full voice turn: transcribe speech, ask Nova with `Ollama_chat()`, optionally
speak the reply with `Piper_speak()`, and return `(user_text, reply_text)`.

```python
heard, reply = server.listen_and_reply("question.wav", talk_back=False)
print("You said:", heard)
print("Nova said:", reply)
```

In the **web interface**:

- Click **MIC** to record from the microphone and send the transcription.
- Toggle **VOICE: ON/OFF** to speak Nova's replies out loud.
- The endpoints behind these buttons are `POST /api/voice/listen` and
  `POST /api/voice/speak`.

---

### Camera (webcam)

Implemented in `Code/nova/camera.py` and wrapped by `server.py`. Uses OpenCV
(`cv2`), imported lazily so Nova runs even when OpenCV or a webcam is missing.
Captures use DirectShow (`CAP_DSHOW`) on Windows with automatic fallback to the
default backend, and reuse a single shared camera handle protected by a lock.

#### `server.Camera_start(index=None)`

Opens the webcam immediately and warms it up. Returns `True` on success; raises
`RuntimeError` if OpenCV is not installed or no camera can be opened. `index`
defaults to `NOVA_CAMERA_INDEX` (`0`).

#### `server.Camera_capture(output_path=None, index=None)`

Takes one photo from the webcam and returns its `Path`.

- `output_path`: Optional `.jpg`/`.jpeg`/`.png` file path. Defaults to a
  timestamped file in `Code/captures/` (`capture-YYYYMMDD-HHMMSS-mmm.jpg`).
- `index`: Optional camera index overriding `NOVA_CAMERA_INDEX` for this call.

Lowercase alias: `server.camera_capture`.

```python
path = server.Camera_capture()
print("Saved:", path)
```

#### `server.Camera_stop()`

Releases the webcam so other applications can use it. Also called automatically
on process exit (`atexit`) and by the `camera` plug-in module's `stop()`.

#### `server.Camera_status()`

Returns `{"opencv_installed": bool, "opened": bool, "available": bool, "index": int}`.

#### Asking Nova about a photo

`server.Ollama_chat(text, images=[base64_jpeg])`, `server.Ollama_stream(...)`,
`server.chat(...)`, and `server.stream_chat(...)` all accept optional `images`
(list of up to 4 base64 JPEG/PNG strings or data URLs). Images are attached to
that turn's Ollama `user` message only; history and memory jobs use text only.

```python
import base64, server

photo = server.Camera_capture()
b64 = base64.b64encode(photo.read_bytes()).decode("ascii")
reply = server.Ollama_chat("Describe what you see.", images=[b64])
```

If the configured `NOVA_MODEL` does not support image input, Nova yields/raises
an error explaining that a vision-capable `NOVA_MODEL` is needed.

#### Camera in the web interface

Click **CAM** to open the optical feed modal:

- **SNAPSHOT** grabs a frame from the browser camera preview (saving a copy to
  `Code/captures/` via `POST /api/camera/save`). If browser camera access is
  unavailable (for example over plain HTTP on a LAN address, or permission
  denied), it automatically falls back to PC webcam capture.
- **PC SNAP** captures directly from the PC webcam via OpenCV
  (`POST /api/camera/capture`) and displays the saved photo.
- **RETAKE** returns to the live preview. **USE PHOTO** attaches the photo to
  the message input; press **TRANSMIT** to send it (empty text defaults to
  `"What do you see in this photo?"`).

---

### Modules

#### `server.Modules_start()`

Discovers `Code/nova/modules/*.py`, calls `setup(backend)` and `start()` on
every enabled module, and returns their status list.

#### `server.Modules_stop()`

Calls `stop()` on every started module.

#### `server.Modules_list()`

Returns status dictionaries for all discovered modules.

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

```python
web_server = server.Server_start()
server.Ollama_start()
server.Modules_start()
try:
    server.Server_serve(web_server)
except KeyboardInterrupt:
    print("\nShutting down.")
finally:
    server.Modules_stop()
    server.Server_stop(web_server)
    server.Ollama_stop()
```

`Code/main.py` uses only these Arduino-style `server.py` functions. The
`--chat` flag runs `chat_loop()` instead, which also calls `Ollama_stop()` in a
`finally` block.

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
| `NOVA_CAMERA_INDEX` | `0` | Webcam device index used by OpenCV |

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
| `POST` | `/api/chat` | `{"message": "...", "images": ["<base64>", ...]}` (`images` optional) → NDJSON lines `{"delta": "..."}` and a final `{"done": true}` |
| `POST` | `/api/mood` | `{"mood": 0}` or `{"delta": 1}` → updated mood payload |
| `POST` | `/api/reset` | `{}` → `{"ok": true}`; clears history only |
| `POST` | `/api/prompt` | `{"system_prompt": "..."}` → `{"ok": true}`; starts a new session |
| `POST` | `/api/memories` | `{"text": "...", "category": "..."}` → added flag, category, memory list |
| `POST` | `/api/memories/delete` | `{"text": "..."}` → deletion result |
| `POST` | `/api/voice/listen` | Optional `{"seconds": 5}` (1–30) → record + transcribe with Whisper, returns `{"ok": true, "text": "..."}` |
| `POST` | `/api/voice/speak` | `{"text": "..."}` → speak with Piper, returns `{"ok": true}` |
| `GET` | `/api/camera/status` | `{"ok": true, "opencv_installed": bool, "opened": bool, "available": bool, "index": int}` |
| `POST` | `/api/camera/capture` | Optional `{"index": 0}` → captures with PC webcam via OpenCV, returns `{"ok": true, "filename": ..., "url": "/captures/...", "path": ...}` (503 on failure) |
| `POST` | `/api/camera/save` | `{"image": "<base64 or data URL>"}` (JPEG/PNG, max 15 MB) → saves to `Code/captures/` and returns same payload (400 on invalid image) |
| `GET` | `/captures/<filename>` | Serves a saved `capture-*` `.jpg`/`.jpeg`/`.png` image from `Code/captures/` |

---

## Modules (Plug-ins)

Nova modules are auto-discovered from `Code/nova/modules/`. Files starting with
`_` (for example `_template.py`) are templates and are ignored. To create a
real module:

```powershell
Copy-Item Code\nova\modules\_template.py Code\nova\modules\my_module.py
```

Edit the new file, set `enabled = True`, and restart Nova. A module looks like:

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

Built-in module:

- `camera.py` (`name = "camera"`, enabled by default) — starts the OpenCV webcam
  on startup. If OpenCV or a webcam is missing, it logs a warning and keeps Nova
  running (`started` is `False` and `status()["error"]` explains why). Calling
  `MODULE.capture(output_path=None)` or `MODULE.capture_frame(path)` captures
  and saves a photo; `stop()` releases the webcam.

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
- `camera_example.py` — capture a photo with `Camera_capture()` (`--ask` also
  sends it to Ollama as an image and speaks the reply)
- `voice_chat_example.py` — audio input -> `Whisper_transcribe()` ->
  `Ollama_chat()` -> `Piper_speak()`

Run one from the project folder:

```powershell
.\.venv\Scripts\python.exe Code\examples\chat_example.py
.\.venv\Scripts\python.exe Code\examples\stt_example.py recording.wav
.\.venv\Scripts\python.exe Code\examples\tts_example.py
.\.venv\Scripts\python.exe Code\examples\camera_example.py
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
and try saving a test WAV with `server.Piper_save("Testing one two three", "test.wav", play=False)`.
Piper writes the WAV header at its own sample rate, so avoid converting it with
a tool that forces a mismatched rate.

**Camera capture fails or "Could not open camera N"**
Install `opencv-python` (`python -m pip install opencv-python`), make sure no
other app (Teams, Zoom, Windows Camera) has exclusive access to the webcam, allow
camera access for desktop apps in Windows **Settings → Privacy & security →
Camera**, and check `NOVA_CAMERA_INDEX` (try `1` if you have multiple cameras).
In a browser opened over `http://<lan-ip>:8765`, `getUserMedia` is blocked by the
browser — use **PC SNAP** instead or open `http://127.0.0.1:8765` on the PC.

**Nova replies that image processing failed**
`NOVA_MODEL` must support vision/image input to answer questions about photos.
Text-only models can still be used for normal chat, and photos are saved in
`Code/captures/` either way.

**Microphone not working / "captured only silence"**
Nova records through the Windows MCI API (`winmm.dll`). If recording fails:

- Open Windows **Settings → Privacy & security → Microphone** and allow desktop
  apps to access the microphone.
- Open **Sound settings → Input**, select the correct input device as the
  default, unmute it, and raise its input level.
- Check hardware mute buttons/switches and test the mic in Windows Voice
  Recorder.
- Try a different microphone if the device reports success but samples are
  essentially flat. On some systems (including the development PC's AMD
  Microphone Array), Windows exposed the device and MCI recording technically
  succeeded while the captured signal was still near-silent.
- MCI can reject unsupported combinations with errors 328/322. Nova requests
  the full 16 kHz mono 16-bit PCM format fields; some microphones prefer stereo
  or a different rate, which would require changing the recording format and
  resampling before Whisper.
- The silence threshold is a peak sample value below `0.001`; a quiet mic that
  is working but very low can trigger it, so raise Windows input gain first.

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
