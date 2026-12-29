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
- **Automatic memories** in five categories with a rolling 10-entry short-term store
- **Persistent mood** from `-5` (mad) to `+5` (happy) that shapes Nova's tone,
  with fast keyword updates plus background model sentiment classification
- **Voice input** with Whisper speech-to-text and a MIC button, including
  Windows MCI recording and silence detection
- **Voice output** with Piper text-to-speech and a VOICE toggle; mood tags and
  markdown are cleaned before speech
- **Editable system prompt** stored in a plain text file
- **Plug-in modules** discovered and started automatically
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
- `ffmpeg` on `PATH` only if you want to transcribe non-WAV audio files

## Install

From the project folder in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install httpx ollama piper-tts faster-whisper
```

Microphone recording uses the built-in Windows MCI API (`winmm.dll`) and audio
playback uses `winsound`, so no extra audio packages are needed.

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
- **MIC** records from the microphone, transcribes with Whisper, and sends the
  text.
- **VOICE: ON/OFF** turns spoken replies on or off.
- **MOOD** shows the current mood score and label.

## Memories

Long-term memories are stored in `Code/memories.json` across five categories:
`short_term`, `personal`, `preferences`, `routine`, and `general`.

Clear facts (explicit `remember that ...` requests, personal details,
preferences, routines, tasks, and greetings) are saved immediately with keyword
classification. Questions, direct commands/requests ("write a poem..."), pure
reactions ("that was really good", "exactly", "lol"), score-only messages
("10/10"), and insults are skipped. Ambiguous messages are reviewed by the
decision model (`qwen3.5:0.8b`) in the background, and its category is only
accepted when the text has matching keyword evidence; otherwise the memory
falls back to `general`. This keeps ambiguous entries out of `personal`. Legacy
`[REMEMBER: ...]` tags are also supported.

Short-term memory keeps a rolling maximum of **10** entries; adding an 11th
removes the oldest. Before each chat request, up to 6 memories whose keywords
overlap the current or recent messages are injected into the prompt with their
category.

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

- **Speech-to-text** uses faster-whisper. Microphone recordings use the built-in
  Windows MCI API at 16 kHz mono 16-bit PCM into
  `Code/recordings/recording.wav`; non-WAV files are converted with `ffmpeg` if
  installed. The first run downloads the Whisper model. Recordings that capture
  only silence (peak sample below `0.001`) raise a clear error instead of being
  sent to Whisper.
- **Text-to-speech** uses Piper with the configured voice file and plays WAV
  audio through the built-in Windows `winsound` player. Mood tags and markdown
  characters are stripped before synthesis, and Piper writes the WAV header at
  its real sample rate (for example 22050 Hz mono 16-bit).

From the web interface, use **MIC** and **VOICE: ON/OFF**. From Python:

```python
server.Ollama_start()
server.Whisper_record(seconds=5)
heard, reply = server.listen_and_reply("question.wav")
server.Piper_speak(reply)
```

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

`Ollama_*`, `Whisper_*`, and `Piper_*` are the primary functions; shorter
aliases (`chat`, `speak`, `listen`, etc.) also work. See
[`DOCUMENTATION.md`](./DOCUMENTATION.md) for every function, setting, endpoint,
and example.

## Modules

Modules are small plug-in files in `Code/nova/modules/` that are discovered and
started automatically. Starter templates are included:

- `_template.py` — generic module
- `_template_piper_tts.py` — Piper text-to-speech module
- `_template_whisper_stt.py` — Whisper speech-to-text module
- `_template_camera.py` — camera starter

To create one:

```powershell
Copy-Item Code\nova\modules\_template.py Code\nova\modules\my_module.py
```

Then edit `name` and `description`, set `enabled = True`, and restart Nova.
Files starting with `_` are ignored. Every module uses the lifecycle
`setup(app)`, `start()`, `stop()`, and `status()`, and can call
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
    tts.py                 Piper text-to-speech + winsound playback
    stt.py                 Whisper speech-to-text + Windows MCI recording
    html_server.py         web routes and static file server
    modules/               auto-discovered plug-ins and templates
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
| `POST` | `/api/chat` | Stream a chat reply as newline-separated JSON |
| `POST` | `/api/mood` | Set mood (`{"mood": 0}`) or adjust (`{"delta": 1}`) |
| `POST` | `/api/reset` | Clear conversation history |
| `POST` | `/api/prompt` | Save a new system prompt (`{"system_prompt": "..."}`) |
| `POST` | `/api/memories` | Add a memory (`{"text": "...", "category": "..."}`) |
| `POST` | `/api/memories/delete` | Delete a memory (`{"text": "..."}`) |
| `POST` | `/api/voice/listen` | Record and transcribe with Whisper |
| `POST` | `/api/voice/speak` | Speak text aloud with Piper |

## Examples

Runnable scripts live in `Code/examples/`:

```powershell
.\.venv\Scripts\python.exe Code\examples\chat_example.py
.\.venv\Scripts\python.exe Code\examples\stt_example.py recording.wav
.\.venv\Scripts\python.exe Code\examples\tts_example.py
.\.venv\Scripts\python.exe Code\examples\voice_chat_example.py question.wav
.\.venv\Scripts\python.exe Code\examples\arduino_style_example.py
```

## Troubleshooting

- **Piper voice file not found** — put the `.onnx` file (and its `.onnx.json`)
  at `voices/glados/glados_piper_medium.onnx`, or set `NOVA_VOICE` to the full
  path of your voice file.
- **Microphone not working / "captured only silence"** — in Windows Settings
  allow microphone access for desktop apps, choose the correct default input
  device under **Sound → Input**, unmute/raise its level, check hardware mute
  switches, and test in Windows Voice Recorder. MCI can record from the device
  while the signal is still silent (as happened on the development PC's AMD
  Microphone Array); try another microphone if needed.
- **Piper sounds glitchy or reads symbols** — mood tags and markdown are already
  stripped before synthesis. Confirm the `.onnx` voice has its matching
  `.onnx.json` next to it and test with `server.Piper_save(..., play=False)`.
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
