# Aibot-pc — Nova v1.0.0

Nova is a local AI workshop companion for **Windows**. It runs on your own PC
with [Ollama](https://ollama.com/), faster-whisper, and Piper: chat through a
browser-based sci-fi interface, keep categorized memories and a persistent mood,
and talk out loud using local speech models. No cloud services or API keys are
needed.

- [Release notes](./RELEASE_NOTES.md)
- [Full library documentation](./DOCUMENTATION.md)
- [Research notes](./RESEARCH_NOTES.md)

## Features

- **Local chat** with `gemma4:e4b-it-qat`, streamed as it is generated (`think: False`)
- **Sci-fi web interface** with mood indicator, voice controls, and memory viewer
- **Automatic memories** in 20 categories with rolling 10-entry short-term
  and 20-entry general stores, plus fuzzy/synonym-aware recall in chat
- **Persistent mood** from `-5` (mad) to `+5` (happy) that shapes Nova's tone,
  with fast keyword updates plus background model sentiment classification
- **Voice input** with faster-whisper, native `waveIn` capture with voice-activity
  detection (auto start/stop on pauses), gain normalization, hallucination
  filtering, and a browser microphone mode with a live level meter, Cancel/Esc,
  mic picker, and automatic PC mic fallback
- **Voice output** with Piper text-to-speech, Win32 `waveOut*` playback, a VOICE
  toggle, and barge-in (pressing MIC stops Nova mid-sentence and drops queued
  speech); mood tags and markdown are cleaned before speech
- **Camera** with a CAM button (live browser preview plus PC webcam capture via
  OpenCV) and optional photo attachments for vision-capable Ollama models.
  Snapshots and attachments stay in RAM (never written to disk); only explicit
  saves write `capture-*` files, which auto-delete by age and count
- **Blurts (spontaneous remarks)** every ~3 minutes in chat (and spoken when
  VOICE is on), with optional webcam peeking, a **BLURT** toggle, and
  double-click-to-blurt-now
- **Editable system prompt** stored in a plain text file
- **Plug-in modules** declared and started individually in `Code/main.py`
- **Arduino-style Python library** in `Code/server.py`

## Requirements

- Windows 10/11, Python 3.10+
- [Ollama](https://ollama.com/) installed, with the chat and decision models pulled:

  ```powershell
  ollama pull gemma4:e4b-it-qat
  ollama pull qwen3.5:0.8b
  ```

- A Piper voice model at `voices/glados/glados_piper_medium.onnx` (or point
  `NOVA_VOICE` at another `.onnx` file). Voice models are ignored by git via
  `voices/`, `*.onnx`, and `*.onnx.json` in `.gitignore`.
- A microphone and speakers for voice features (optional)
- A webcam for camera features (optional; OpenCV via `opencv-python`)
- `ffmpeg` on `PATH` only if you want to transcribe non-WAV audio files

## Install

From the project folder in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install httpx ollama piper-tts faster-whisper
```

Microphone recording uses the built-in Win32 `waveIn*` API and playback uses
`waveOut*` (both in `winmm.dll` via `ctypes`), so no extra Python audio packages
are needed. In the browser on `localhost`/`127.0.0.1` (or HTTPS), voice input
uses the browser's own microphone with automatic fallback to the PC microphone.

For PC-side camera capture (`server.Camera_capture()` and the **PC SNAP**
button), install OpenCV:

```powershell
python -m pip install opencv-python
```

The browser live preview and **SNAPSHOT** button work without OpenCV when
Nova is opened from `localhost`/`127.0.0.1` (or HTTPS).

## Run

Start the web interface:

```powershell
.\.venv\Scripts\python.exe Code\main.py
```

Open `http://127.0.0.1:8765` in a browser (or `http://<pc-ip>:8765` when bound
to the LAN with `NOVA_HOST=0.0.0.0`).

For the terminal chat loop instead of the web interface:

```powershell
.\.venv\Scripts\python.exe Code\main.py --chat
```

In `--chat` mode, type a message and press Enter to chat (replies are spoken
aloud), or type `v` (also `mic` or `voice`) to speak into the PC microphone —
recording starts on your voice and stops after a short pause. Pressing plain
Enter, silence, or a mic error just returns to the prompt instead of exiting;
type `quit` / `exit` / `q` or press Ctrl+C to quit.

`Code/server.py` also starts the web interface when run directly:

```powershell
.\.venv\Scripts\python.exe Code\server.py
```

Press **Ctrl+C** to stop. Ollama itself stays running; Nova unloads its models
from Ollama's RAM on exit so your memory is freed.

### Model memory behavior

- While Nova is running, every request sends `keep_alive: -1` (configurable via
  `NOVA_KEEP_ALIVE`), so `gemma4:e4b-it-qat` and `qwen3.5:0.8b` stay loaded in
  RAM and replies do not wait for a model reload.
- This per-request setting overrides Ollama's own `OLLAMA_KEEP_ALIVE` (for
  example `0s` set in the shell or on the Ollama server).
- When the Nova process ends normally or via Ctrl+C, `Ollama_stop()` sends
  `keep_alive=0` for both models to unload them. If the process is hard-killed
  (Task Manager *End task*), Python cannot run cleanup; use
  `ollama stop gemma4:e4b-it-qat` manually in that case.

## Configuration

Set environment variables in PowerShell before starting Nova:

| Variable | Default | Description |
| --- | --- | --- |
| `NOVA_MODEL` | `gemma4:e4b-it-qat` | Main Ollama chat model |
| `NOVA_DECISION_MODEL` | `qwen3.5:0.8b` | Small model used to classify ambiguous memories and mood changes |
| `NOVA_HOST` | `127.0.0.1` | Web server address (`0.0.0.0` for LAN access) |
| `NOVA_PORT` | `8765` | Web server port |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server URL |
| `NOVA_KEEP_ALIVE` | `-1` | How long models stay loaded while Nova runs (`-1` = forever; overrides Ollama's `OLLAMA_KEEP_ALIVE`). Models unload automatically on exit. |
| `NOVA_VOICE` | `voices/glados/glados_piper_medium.onnx` | Piper `.onnx` voice file |
| `NOVA_WHISPER_MODEL` | `base` | faster-whisper model size/name |
| `NOVA_WHISPER_DEVICE` | `cpu` | Whisper device |
| `NOVA_WHISPER_COMPUTE_TYPE` | `int8` | Whisper speed/memory mode |
| `NOVA_WHISPER_LANGUAGE` | `en` | Language hint for Whisper; set to `auto` (or empty) for auto-detect |
| `NOVA_WHISPER_PROMPT` | *(empty)* | Optional `initial_prompt` context hint for Whisper (off by default to avoid prompt hallucinations on quiet audio) |
| `NOVA_MIC_DEVICE` | *(default)* | Server-side microphone index or name substring (`None`/empty = Windows default input) |
| `NOVA_MIC_MAX_SECONDS` | `20` | Maximum voice-activated recording length (seconds) |
| `NOVA_MIC_SILENCE_SECONDS` | `1.2` | Silence duration after speech that ends a voice-activated recording (seconds) |
| `NOVA_MIC_START_TIMEOUT` | `8` | Max wait for speech to begin before returning empty (seconds) |
| `NOVA_CAMERA_INDEX` | `0` | Webcam device index used by OpenCV (`Camera_start()` / `Camera_capture()`) |
| `NOVA_CAPTURE_MAX_AGE` | `3600` | Auto-delete saved `capture-*` photos older than this many seconds (`0` disables age cleanup) |
| `NOVA_CAPTURE_KEEP` | `20` | Keep at most this many saved `capture-*` photos in `Code/captures/` (newest kept) |
| `NOVA_BLURT_ENABLED` | `1` | Start with spontaneous blurts enabled (`0`/`false` to disable) |
| `NOVA_BLURT_INTERVAL` | `180` | Idle seconds (no mic, chat, or speech) before an automatic blurt (~3 minutes; range 5–3600) |
| `NOVA_BLURT_CAMERA` | `1` | `1` lets Nova take a RAM-only webcam snapshot and comment on what it sees, falling back to text if unavailable |
| `NOVA_MAX_SHORT_TERM_MEMORIES` | `10` | Rolling cap on `short_term` memories (oldest dropped) |
| `NOVA_MAX_GENERAL_MEMORIES` | `20` | Rolling cap on `general` memories (oldest dropped) |
| `NOVA_MAX_INJECTED_MEMORIES` | `6` | Max memories included with one chat turn |

Legacy `AIBOT_MODEL`, `AIBOT_HOST`, and `AIBOT_PORT` variables are still
accepted. Example:

```powershell
$env:NOVA_HOST="0.0.0.0"; $env:NOVA_WHISPER_MODEL="tiny.en"; .\.venv\Scripts\python.exe Code\main.py
```

To clear an environment variable for the current PowerShell session:

```powershell
Remove-Item Env:NOVA_HOST
```

## Web interface

- **TRANSMIT** sends a message and streams Nova's reply.
- **NEW SESSION** clears the chat history; memories, mood, and prompt stay.
- **MEMORIES** opens categorized memories where you can filter, add (with
  auto-classification or a category override), or delete entries.
- **SYSTEM PROMPT** edits `Code/prompts/system_prompt.txt`; saving starts a new
  session.
- **MIC** records from a microphone, transcribes with Whisper, and sends the
  text automatically. A mic status bar appears with a live input level meter
  and source picker (`MIC: AUTO`, `MIC: BROWSER`, `MIC: PC DEFAULT`, or a
  specific PC device).
  - On `localhost`/`127.0.0.1` or HTTPS, the browser microphone is used by
    default: click **MIC** to start, then click **STOP** (or just pause
    speaking) to send. **Cancel** or **Esc** aborts without sending.
  - Pressing **MIC** barges in on Nova's voice: current speech is cut off
    immediately and queued lines are dropped. While any mic is recording, Nova
    never speaks over it (`/api/voice/speak` returns `skipped: true`).
  - If browser mic capture is unavailable (e.g. plain HTTP on a LAN IP, mic
    permission denied, or browser audio clock stalled), it automatically falls
    back to the PC's `waveIn` microphone (`POST /api/voice/listen`), which stops
    and sends automatically after a 1.2s pause (up to 20s). With PC mic mode,
    clicking **STOP** (second MIC click), **Cancel**, or **Esc** cancels the PC
    recording without sending anything.
- **CAM** opens the camera window. **SNAPSHOT** captures a photo in memory (from
  the browser preview, or automatically from the PC webcam if browser camera
  access is unavailable), and **PC SNAP** captures from the PC webcam via
  OpenCV. Neither writes a file to disk. Click **USE PHOTO** to attach it to
  your next message, then **TRANSMIT**. Leave the text box empty to ask Nova to
  describe the photo.
- **BLURT: ON/OFF** toggles spontaneous blurts. **Double-click** it to make Nova
  blurt once right away (even while blurts are toggled off).
- **VOICE: ON/OFF** turns spoken replies on or off (turning it off also stops
  any speech in progress). On page load, the button shows a warning highlight
  and tooltip when Windows reports the default speakers muted or at 0 volume.
- **MOOD** shows the current mood score and label.

## Memories

Long-term memories are stored in `Code/memories.json` across 20 categories:
`short_term`, `personal`, `preferences`, `routine`, `projects`, `work`,
`education`, `family`, `relationships`, `pets`, `health`, `location`, `hobbies`,
`goals`, `skills`, `technology`, `devices`, `possessions`, `important_dates`,
and `general`. The classifier uses category-specific examples and tolerates
common misspellings of "favorite" when identifying preferences.

Clear facts (explicit `remember that ...` requests, personal details,
preferences, routines, tasks, and greetings) are saved immediately with keyword
classification. Questions, direct commands/requests ("write a poem..."), pure
reactions ("that was really good", "exactly", "lol"), score-only messages
("10/10"), and insults are skipped. Ambiguous messages are reviewed by the
decision model (`qwen3.5:0.8b`) in the background, and its category is only
accepted when the text has matching keyword evidence; otherwise the memory
falls back to `general`. This keeps ambiguous entries out of `personal`. Legacy
`[REMEMBER: ...]` tags are also supported.

`short_term` memory keeps a rolling maximum of **10** entries and `general`
keeps **20** (`NOVA_MAX_GENERAL_MEMORIES`); adding one beyond the cap drops the
oldest of that category.

Recall in chat (`relevant_memories`) uses stemming, synonym groups, and fuzzy
word matching, so small typos or related words still find a memory. Explicit
recall questions ("what do you remember about...", "do you remember...") search
the full memory store and fill remaining slots with recent memories. Normal
chat injects up to `NOVA_MAX_INJECTED_MEMORIES` (default 6) keyword/synonym
matches, topping up with a few recent general memories when matches are sparse.
Noise such as bare greetings ("hi", "hello") or reactions ("exactly") is kept
out of prompt recall even if an old entry exists on disk, and `[REMEMBER: ...]`
tags with non-fact text are rejected. `server.find_memories(query)` performs a
strict search without recent-memory filler.

## Mood

Nova has a persistent mood from `-5` (mad) to `+5` (happy), stored in
`Code/mood.json`. A fast sentiment check updates the mood by `-2` to `+2` on
each user message, clamps it to `-5..+5`, and saves it. When the keyword check
finds no sentiment, the decision model (`qwen3.5:0.8b`) classifies the message
in the background; the UI polls `/api/mood` until pending updates finish. The
current mood appears in the interface and is included in each chat request as a
bracketed line so Nova's tone follows it. Nova can describe its mood naturally
when asked, without reading out the bracketed number/label verbatim. Starting a
new session keeps the mood. You can also set or nudge it manually with
`POST /api/mood` using `{"mood": 0}` or `{"delta": 1}`.

## Voice

- **Speech-to-text** uses faster-whisper. PC microphone capture uses the native
  Windows `waveIn*` API (`winmm.dll`) at 16 kHz mono 16-bit PCM (with automatic
  format fallbacks if a driver rejects 16 kHz mono, resampling to 16 kHz and
  picking the loudest channel on mic arrays). It removes DC offset and boosts
  quiet speech RMS before encoding.
  - `server.Whisper_listen()` uses **voice-activity detection** by default: it
    keeps ~350 ms pre-roll, triggers on speech, stops after
    `NOVA_MIC_SILENCE_SECONDS` (1.2s) of silence, caps recordings at
    `NOVA_MIC_MAX_SECONDS` (20s), and raises a clear "No speech detected" error
    (HTTP 503 from `/api/voice/listen`) if speech never starts within
    `NOVA_MIC_START_TIMEOUT` (8s). `server.Whisper_record(seconds=5)` still
    records a fixed 5s clip (`vad=False`) into `Code/recordings/recording.wav`.
  - Dead or silent mics are caught before Whisper runs (peak below `0.0004`
    raises an actionable Windows Sound settings error). Only one server
    recording can run at a time (overlapping requests get HTTP 409), and
    `server.Whisper_cancel_recording()` cancels cleanly without writing a file.
  - Whisper decoding uses Silero `vad_filter=True` (retrying without VAD if it
    errors), `language="en"` by default (`NOVA_WHISPER_LANGUAGE`), and
    `condition_on_previous_text=False`, plus per-segment `no_speech_prob` /
    `avg_logprob` checks and junk/loop/typical-hallucination filtering
    ("thanks for watching", repeated single-word loops, etc.). Non-WAV files are
    converted with `ffmpeg` if installed. The first run downloads the model.
  - Browser mic recordings are captured as PCM, resampled to 16 kHz 16-bit WAV,
    and uploaded to `POST /api/voice/transcribe`; the temporary server file is
    always deleted immediately after transcription. The capture graph runs on
    a no-output sink (`sinkId: {type: "none"}`) so Web Audio never freezes when
    Windows speakers are unplugged/stalled, with a 2.5s watchdog that falls back
    to the PC mic if audio callbacks stall.
- **Text-to-speech** uses Piper with the configured voice file and plays WAV
  audio via Win32 `waveOut*` (`waveOutOpen`/`waveOutWrite`/`waveOutReset`).
  Speech is serialized with a lock so utterances never overlap, mood tags and
  markdown are stripped before synthesis, and Piper writes the WAV header at its
  real sample rate. `server.Piper_stop_speaking()` (and `/api/voice/stop` or
  pressing MIC) resets playback in ~15 ms and cancels any queued utterances.
  Playback also has a bounded wait (clip duration + 6s grace) so a stalled or
  disconnected Windows speaker endpoint can never hang a reply forever.

From the web interface, use **MIC**, **VOICE: ON/OFF**, and the mic source
dropdown. From Python:

```python
import sys
sys.path.insert(0, "Code")
import server

server.Ollama_start()
print(server.Whisper_list_microphones())     # [{index, name, channels}, ...]
server.Whisper_set_mic_device(None)          # None = Windows default; or index/name
text = server.Whisper_listen()               # speak; stops on pause (VAD)
reply = server.Ollama_chat(text)
server.Piper_speak(reply)
server.Piper_stop_speaking()                 # cut off speech + drop queued lines

path = server.Whisper_record(seconds=5)      # fixed 5s recording -> WAV Path
heard, reply = server.listen_and_reply("question.wav", talk_back=True)
```

## Blurts (spontaneous remarks)

After **3 minutes with no activity** — no microphone recording, no chat turn,
and no speech playing — Nova takes a RAM-only webcam snapshot and comments on
what it sees (`NOVA_BLURT_INTERVAL`, default 180 seconds), like a workshop buddy
thinking out loud. Blurts:

- Appear in the web chat with a `NOVA · BLURT` tag and are spoken with Piper
  when **VOICE** is on.
- **Never touch chat history, mood, or memories.** The blurt worker calls
  `ollama.stream_chat` directly with its own prompt (plus a few of its recent
  blurts so it does not repeat itself), cleans the text, and queues it for the
  browser to poll.
- **Wait for real inactivity:** the countdown restarts whenever the mic is
  active, a chat reply is streaming, or Nova is speaking; after the blurt
  finishes the next 3-minute countdown begins. The web page also holds
  displaying and speaking queued blurts until no reply is streaming (`busy`) and
  no mic is recording (`recording`) so remarks never interrupt you.
- **Camera-first by default:** `NOVA_BLURT_CAMERA=1` makes Nova capture a
  RAM-only webcam snapshot and ask the model to comment on what it sees. The
  photo is never saved to disk, and if no camera is available or the model lacks
  vision it falls back to a text-only blurt (`NOVA_BLURT_CAMERA=0` disables the
  camera peek).
- Blurts are not added to the server chat `history`, so they never appear as
  user turns or bloat later prompts.

Controls:

- **UI:** click **BLURT: ON/OFF** to toggle; **double-click** it to trigger one
  blurt right now.
- **Python:** `server.Blurt_start()`, `server.Blurt_stop()`,
  `server.Blurt_now()`, `server.Blurt_configure(enabled=..., camera=..., interval=...)`,
  and `server.Blurt_status()`.
- **HTTP:** `POST /api/blurt` with `{"enabled": true/false, "interval": 180, "camera": true, "trigger": true}`
  and `GET /api/blurts?since=<last_id>` → `{"ok": true, "enabled": ..., "last_id": ..., "blurts": [...]}`.
- Plug-in module: `blurt` (`BlurtModule`, `name = "blurt"`, enabled by default)
  starts the background `nova-blurt` thread on web server startup and stops it
  on shutdown.

## Camera

Nova captures webcam photos with OpenCV (`Code/nova/camera.py`), wrapped in the
Arduino-style functions in `Code/server.py` and auto-started as the `camera`
plug-in module. Captures stay in **RAM** by default — chat attachments, browser
**SNAPSHOT**, **PC SNAP**, and blurt camera peeks write **zero files to disk**:

```python
import sys
sys.path.insert(0, "Code")
import server

server.Camera_start()                       # open the webcam now
b64 = server.Camera_capture_base64()        # base64 JPEG in RAM, no file written
reply = server.Ollama_chat("What do you see in this photo?", images=[b64])
print(reply)
server.Piper_speak(reply)

path = server.Camera_capture()              # explicit save -> Path in Code/captures/
print("Saved photo to", path)
server.Camera_stop()                        # release the webcam for other apps
```

`server.Camera_capture(output_path=None, index=None)` is the explicit *save to
disk* helper (and `POST /api/camera/save` saves a supplied base64 image). Files
named `capture-*` (`.jpg`/`.jpeg`/`.png`) in `Code/captures/` are automatically
deleted when they get older than `NOVA_CAPTURE_MAX_AGE` (default `3600` seconds =
1 hour) or exceed `NOVA_CAPTURE_KEEP` (default `20`, oldest deleted first).
Cleanup runs on capture/save, startup, and via `server.Camera_cleanup()`, and
**never touches custom-named files** you saved there yourself. `Code/captures/`
is ignored by git.

`NOVA_MODEL` must support vision/image input to describe photos. Sending an
image to a text-only model returns a clear error suggesting a vision-capable
`NOVA_MODEL`. Conversation history stays text-only so large base64 strings are
not re-sent on later turns.

## Using Nova as a library

All easy functions live in `Code/server.py`, using Arduino-style names:

```python
import sys
sys.path.insert(0, "Code")
import server

server.Ollama_start()
reply = server.Ollama_chat("Hello Nova")
print(reply)
server.Piper_speak(reply)

path = server.Whisper_record(seconds=5)
text = server.Whisper_transcribe(path)

heard, reply = server.listen_and_reply("question.wav")
```

`Ollama_*`, `Whisper_*`, `Piper_*`, and `Camera_*` are the primary functions;
shorter aliases (`chat`, `speak`, `listen`, `camera_capture`, etc.) also work. See
[`DOCUMENTATION.md`](./DOCUMENTATION.md) for every function, setting, endpoint,
and example.

## Modules

Modules are small plug-in files in `Code/nova/modules/`. Each module used by
Nova is imported and started individually in `Code/main.py` (`Module_start` /
`Module_stop`) instead of auto-starting every file in the folder.

Built-in modules declared in `main.py`:

- `camera.py` — opens the webcam via `nova.camera`, captures in RAM with
  `MODULE.capture_base64()` or to disk with `MODULE.capture(path)` (also
  `MODULE.capture_frame(path)`), and releases the camera on shutdown. If no
  camera or OpenCV is available at startup, Nova still runs and reports the
  reason in the module status.
- `blurt.py` — starts Nova's spontaneous blurt thread via `nova.blurt` and
  stops it on shutdown. `MODULE.blurt_now()` triggers an immediate blurt; its
  `status()` includes `enabled`, `interval`, `camera`, `last_id`, and
  `last_error`.

Starter templates are also included:

- `_template.py` — generic module
- `_template_piper_tts.py` — Piper text-to-speech module
- `_template_whisper_stt.py` — Whisper speech-to-text module
- `_template_camera.py` — starting point for custom camera hardware (such as
  picamera2)

To create one:

```powershell
Copy-Item Code\nova\modules\_template.py Code\nova\modules\my_module.py
```

Then edit `name` and `description`, set `enabled = True`, import its `MODULE` in
`Code/main.py`, and start it there with `server.Module_start(my_module)` (and
stop it with `server.Module_stop(my_module)` on shutdown). Every module uses the
lifecycle `setup(app)`, `start()`, `stop()`, and `status()`, and can call
`self.app.get_reply(...)` or `self.app.stream_chat_response(...)` to talk to
Nova.

## Project structure

```text
Code/
  main.py                  main entry point and terminal chat loop
  server.py                import this: all easy named functions
  nova/
    config.py              environment settings, paths, and constants
    backend.py             high-level chat, memory, and mood logic
    ollama.py              Ollama chat, streaming, keep-alive, and shutdown
    memory.py              categorized memory storage and search
    mood.py                persistent mood and sentiment updates
    tts.py                 Piper text-to-speech + waveOut playback & barge-in
    stt.py                 Whisper speech-to-text + waveIn VAD recording
    camera.py              OpenCV webcam capture (RAM-only or saved) and helpers
    blurt.py               spontaneous blurt background loop and queue
    html_server.py         web routes and static file server
    modules/               explicitly declared plug-ins and templates
  static/                  sci-fi HTML/CSS/JS interface
  examples/                runnable example scripts
  prompts/system_prompt.txt
  memories.json
  mood.json
DOCUMENTATION.md           full library reference
RESEARCH_NOTES.md          troubleshooting findings and design notes
RELEASE_NOTES.md           release summary
voices/                    local Piper voice models (ignored by git)
```

## HTTP API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/state` | Model names, prompt, history, mood, pending updates |
| `GET` | `/api/mood` | Current mood and label |
| `GET` | `/api/memories` | Saved memories and category list |
| `POST` | `/api/chat` | Stream a chat reply as newline-separated JSON; optional `"images": ["<base64>", ...]` (up to 4 JPEG/PNG images) |
| `POST` | `/api/mood` | Set mood (`{"mood": 0}`) or adjust (`{"delta": 1}`) |
| `POST` | `/api/reset` | Clear conversation history |
| `POST` | `/api/prompt` | Save a new system prompt (`{"system_prompt": "..."}`) |
| `POST` | `/api/memories` | Add a memory (`{"text": "...", "category": "..."}`) |
| `POST` | `/api/memories/delete` | Delete a memory (`{"text": "..."}`) |
| `POST` | `/api/voice/listen` | Record PC mic + transcribe with Whisper. Body options: `seconds` (1–30, used when `vad:false`), `vad` (default `true`), `device`, `max_seconds` (2–60), `silence_seconds`, `start_timeout`. Returns `{"ok": true, "text": "...", "empty": bool}` (plus `"cancelled": true` if cancelled), `409` if mic already recording, `503` on mic failure |
| `POST` | `/api/voice/transcribe` | Transcribe a browser-recorded WAV: `{"audio": "<base64 or data URL>", "language": optional}` (RIFF/WAVE required, max 24 MB base64) → `{"ok": true, "text": "...", "empty": bool}`; `400` on invalid data, `413` if too large, `503` on recognition failure. Temp file always deleted |
| `POST` | `/api/voice/stop` | Stop Nova speech immediately and cancel queued utterances → `{"ok": true}` |
| `GET` | `/api/voice/mic` | Mic devices, `recording`, `mic_active`, `browser_mic_active`, `speaking_tts`, `configured_device`, `whisper_model`, `language`, and `audio` (`render`/`capture` Windows volume & mute info) |
| `POST` | `/api/voice/mic` | Configure mic state: `{"device": index-or-name-or-null}` (`400` if not found), `{"recording": true/false}` (reports browser mic activity; `true` also stops TTS immediately), `{"cancel": true}` (cancels server recording and browser mic state) → `{"ok": true, ...mic status}` |
| `POST` | `/api/voice/speak` | Speak text aloud with Piper. Skipped (`{"ok": true, "skipped": true, "reason": "mic active"}`) while a mic is recording unless `{"force": true}` |
| `GET` | `/api/camera/status` | Camera status (`opencv_installed`, `opened`, `available`, `index`) |
| `POST` | `/api/camera/capture` | Capture with PC webcam (OpenCV). Default is RAM-only: returns `{"ok": true, "saved": false, "image": "<base64>", "data_url": ..., "mime": "image/jpeg"}`, zero files written. Pass `{"save": true, "index": 0}` to save a `capture-*` file (`filename`, `url`, `path` returned) |
| `POST` | `/api/camera/save` | Explicitly save a base64 snapshot to disk (`{"image": "<base64 or data URL>"}`, max 15 MB) → `{"ok": true, "filename": ..., "url": "/captures/...", ...}` (auto-cleaned under `capture-*` rules) |
| `GET` | `/captures/<filename>` | View a saved `capture-*` photo from `Code/captures/` |
| `POST` | `/api/blurt` | Configure blurts (`enabled`, `camera`, `interval` in 5–3600s) or trigger one (`{"trigger": true}`) → `{"ok": true, "enabled": ..., "interval": ..., "camera": ..., "last_id": ...}` |
| `GET` | `/api/blurts?since=<id>` | Poll blurts with `id > since` (used by the web UI every 5s) → `{"ok": true, ...status, "blurts": [{"id", "text", "time", "manual"}]}` |

## Examples

Runnable scripts live in `Code/examples/`:

```powershell
.\.venv\Scripts\python.exe Code\examples\chat_example.py
.\.venv\Scripts\python.exe Code\examples\stt_example.py recording.wav
.\.venv\Scripts\python.exe Code\examples\tts_example.py
.\.venv\Scripts\python.exe Code\examples\camera_example.py
.\.venv\Scripts\python.exe Code\examples\voice_chat_example.py question.wav
.\.venv\Scripts\python.exe Code\examples\arduino_style_example.py
```

## Troubleshooting

- **Piper voice file not found** — put the `.onnx` file (and its `.onnx.json`)
  at `voices/glados/glados_piper_medium.onnx`, or set `NOVA_VOICE` to the full
  path of your voice file.
- **Nova speaks but you hear nothing / VOICE button shows a warning** — check
  Windows **Settings → System → Sound → Output**: select an active speaker or
  headphone device and raise its volume above 0 / unmute. On the development
  PC, `Speaker (Realtek(R) Audio)` was muted at volume `0.0` with no active
  speaker endpoints, so Windows audio buffers never played. Nova warns in the
  terminal if `waveOut` cannot open an output device or times out without
  consuming audio, and the VOICE button shows a tooltip warning when Windows
  reports mute/0 volume. Python-side TTS is unaffected by browser speaker
  state; browser `speechSynthesis` is not used (Piper is server-side).
- **Microphone not working / "near-silent audio" / "No speech detected"** — in
  Windows Settings allow microphone access for desktop apps, choose the correct
  default input device under **Sound → Input**, unmute/raise its level, check
  hardware mute switches, and test in Windows Voice Recorder. Use the mic source
  dropdown next to MIC in the UI (or `server.Whisper_set_mic_device(index_or_name)`) to pick
  a specific input device; `GET /api/voice/mic` shows `devices` and live Windows
  input volume/mute (`audio.capture`) plus `mic_active`. On the development PC
  the built-in `Microphone Array (AMD Audio Device)` only produces `-1/0/+1`
  dither (~3e-5 peak) even at 82% unmuted volume — a driver/noise-gate or silent
  room issue, not a code failure. In a browser, check the live meter bar: if the
  bar moves, sound is reaching the browser.
- **Whisper mishears short phrases or outputs junk on silence** — Whisper
  defaults to English (`NOVA_WHISPER_LANGUAGE=en`); set it to another ISO code
  or `auto` if you speak a different language. Leave `NOVA_WHISPER_PROMPT`
  empty unless you need domain words (prompt text can be echoed on near-silence).
  Silence and low-confidence segments are already filtered out: a browser mic
  clip with no recognizable speech returns `{"empty": true}` and is not sent to
  chat, while a PC mic recording that is digital near-silence (peak `< 0.0004`)
  or hears no speech within 8s fails early with a `503` explaining how to adjust
  Windows Sound settings (and never sends anything to `/api/chat`).
- **Camera capture fails / "Could not open camera"** — install `opencv-python`
  (`python -m pip install opencv-python`), close other apps using the webcam
  (Teams, Zoom, Camera app), allow desktop app camera access in Windows
  **Settings → Privacy & security → Camera**, and try another device index with
  `$env:NOVA_CAMERA_INDEX="1"`. Over plain HTTP on a LAN address, browsers block
  `getUserMedia`, so use **PC SNAP** or open `http://127.0.0.1:8765` locally.
- **Nova cannot describe an attached photo** — check that `NOVA_MODEL` supports
  vision input. Photos attached in chat are RAM-only and are not saved to disk
  either way. Only explicit saves (`Camera_capture()` or `POST /api/camera/save`)
  write `capture-*` files to `Code/captures/`, and those auto-delete.
- **Piper sounds glitchy or reads symbols** — mood tags and markdown are already
  stripped before synthesis. Confirm the `.onnx` voice has its matching
  `.onnx.json` next to it and test saving without playback via
  `server.Piper_save("Testing one two three", "test.wav")` (or
  `server.Piper_speak("Testing one two three", "test.wav", play=False)`).
- **Mood does not change** — subtle sentiment is classified in the background;
  make sure Ollama is running and `qwen3.5:0.8b` is pulled. Neutral messages and
  questions intentionally leave mood unchanged. Nova may mention its mood
  naturally when asked; check `Code/prompts/system_prompt.txt` if it refuses.
- **Decision model returns empty JSON** — reasoning-capable models like
  `qwen3.5` need `think=False` (already set in `Code/nova/ollama.py`). A hard
  kill also bypasses model unloading; run `ollama stop qwen3.5:0.8b` manually.
- **Model reloads between messages** — check `NOVA_KEEP_ALIVE` / `OLLAMA_KEEP_ALIVE`
  and confirm Ollama is running; see [Model memory behavior](#model-memory-behavior).
- **Whisper first run is slow** — the model downloads once and is then cached;
  set `$env:NOVA_WHISPER_MODEL="tiny.en"` for a smaller, faster model.
- **Ollama connection error** — run `ollama pull gemma4:e4b-it-qat` and
  `ollama pull qwen3.5:0.8b`, and make sure `ollama serve` is running.

More detail is in [`DOCUMENTATION.md`](./DOCUMENTATION.md).
