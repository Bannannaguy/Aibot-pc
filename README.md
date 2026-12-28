# Aibot-pc - Nova v1.0.0

Nova is a local AI workshop companion that runs on your own hardware.
It chats through a browser-based sci-fi interface, keeps categorized memories
and a persistent mood, and can listen and talk using local speech models.
It works on Windows and Linux (including Raspberry Pi) using Ollama,
faster-whisper, and Piper.

For a summary of this first release, see [RELEASE_NOTES.md](./RELEASE_NOTES.md).

## Features

- **Local chat** with Ollama, streaming replies as they are generated
- **Sci-fi web interface** with mood indicator, voice controls, and memory viewer
- **Automatic memories** in five categories with a rolling 10-entry short-term store
- **Persistent mood** from `-5` (mad) to `+5` (happy) that shapes Nova's tone
- **Voice input** with Whisper speech-to-text and a microphone button
- **Voice output** with Piper text-to-speech and a VOICE toggle
- **Editable system prompt** stored in a plain text file
- **Plug-in modules** that are discovered and started automatically
- **Arduino-style Python library** in `Code/server.py` with full reference docs

## Requirements

- Python 3.10+ (Windows or Linux)
- [Ollama](https://ollama.com/) installed and running, with the chat and decision models pulled:

```powershell
ollama pull qwen2.5:3b
ollama pull qwen2.5:0.5b
```

- A Piper voice model at `voices/glados/glados_piper_medium.onnx`
  (or set `NOVA_VOICE` to another `.onnx` file)
- A working microphone/speakers for voice features (optional)

## Install (Windows / PowerShell)

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install httpx ollama piper-tts faster-whisper
```

## Install (Linux / Raspberry Pi)

```bash
sudo apt update
sudo apt install -y git python3-venv python3-pip alsa-utils
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install httpx ollama piper-tts faster-whisper
```

`alsa-utils` provides `arecord`/`aplay` on Linux. Windows uses built-in audio APIs.

## Run (Windows)

```powershell
.\.venv\Scripts\python.exe Code\main.py
```

Open `http://127.0.0.1:8765` in a browser (or `http://<pc-ip>:8765` if bound
to the LAN). To use the simple terminal chat loop instead of the web interface:

```powershell
.\.venv\Scripts\python.exe Code\main.py --chat
```

`Code/server.py` also starts the web interface when run directly:

```powershell
.\.venv\Scripts\python.exe Code\server.py
```

## Run (Linux / Raspberry Pi)

```bash
.venv/bin/python Code/main.py
```

## Configuration

Set environment variables before starting Nova:

| Variable | Default | Description |
| --- | --- | --- |
| `NOVA_MODEL` | `qwen2.5:3b` | Ollama chat model |
| `NOVA_DECISION_MODEL` | `qwen2.5:0.5b` | Model used to classify ambiguous memories |
| `NOVA_HOST` | `127.0.0.1` | Web server address (`0.0.0.0` for LAN access) |
| `NOVA_PORT` | `8765` | Web server port |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server URL |
| `OLLAMA_KEEP_ALIVE` | `-1` | How long Ollama keeps models loaded (`-1` = forever) |
| `NOVA_VOICE` | `voices/glados/glados_piper_medium.onnx` | Piper voice model |
| `NOVA_WHISPER_MODEL` | `base` | faster-whisper model size or name |
| `NOVA_WHISPER_DEVICE` | `cpu` | Whisper device |
| `NOVA_WHISPER_COMPUTE_TYPE` | `int8` | Whisper speed/memory mode |
| `NOVA_RECORD_DEVICE` | system default | Optional Linux `arecord` microphone device (ignored on Windows) |

Legacy `AIBOT_MODEL`, `AIBOT_HOST`, and `AIBOT_PORT` variables are still
accepted.

Example (Windows PowerShell):

```powershell
$env:NOVA_HOST="0.0.0.0"; $env:NOVA_WHISPER_MODEL="tiny.en"; .\.venv\Scripts\python.exe Code\main.py
```

Example (Linux):

```bash
NOVA_HOST=0.0.0.0 NOVA_WHISPER_MODEL=tiny.en .venv/bin/python Code/main.py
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

Nova stores long-term memories in `Code/memories.json` across five categories:
`short_term`, `personal`, `preferences`, `routine`, and `general`.

Clear facts (explicit `remember that ...` requests, personal details,
preferences, routines, tasks, and greetings) are saved immediately with keyword
classification. Ambiguous messages are reviewed by the decision model. Legacy
`[REMEMBER: ...]` tags are also supported.

Short-term memory keeps a rolling maximum of **10** entries; adding an 11th
removes the oldest short-term memory. Before each chat request, memories whose
keywords overlap the current or recent messages are injected into the prompt
with their category (up to 6 memories).

## Mood

Nova has a persistent mood from `-5` (mad at the user) to `+5` (happy), stored
in `Code/mood.json`. A fast sentiment check updates the mood by `-2` to `+2`
on each user message, clamps it to `-5..+5`, and saves it. The current mood is
shown in the interface and included in the next chat request so Nova's tone
follows it. Starting a new session keeps the mood. You can also set or nudge it
manually with `POST /api/mood` using `{"mood": 0}` or `{"delta": 1}`.

## Voice

- **Speech-to-text** uses faster-whisper. Microphone recordings use `arecord`
  at 16 kHz mono, and non-WAV files are converted with `ffmpeg` when it is
  installed. The first run downloads the Whisper model.
- **Text-to-speech** uses Piper with the configured voice file and plays audio
  through `aplay` or `paplay`.

From the web interface, use **MIC** and **VOICE**. From Python:

```python
server.Ollama_start()
server.Piper_start()
server.Whisper_start()

reply = server.Ollama_chat("Hello Nova")
server.Piper_speak(reply)

path = server.Whisper_record(seconds=5)
text = server.Whisper_transcribe(path)

heard, reply = server.listen_and_reply("question.wav")
```

## Using Nova as a library

All easy functions live in `Code/server.py`:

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
```

The named `Ollama_*`, `Whisper_*`, and `Piper_*` functions are the ones used
throughout `DOCUMENTATION.md` and the example scripts. Short aliases still work
for compatibility. See [`DOCUMENTATION.md`](DOCUMENTATION.md) for every
function, setting, and example.

## Modules

Modules are small, focused plug-in files in `Code/nova/modules/` that are
discovered and started automatically. Starter templates are included:

- `_template.py` — generic module
- `_template_piper_tts.py` — Piper text-to-speech module
- `_template_whisper_stt.py` — Whisper speech-to-text module
- `_template_camera.py` — camera starter

To create one, copy a template, remove the leading underscore, edit `name`,
`description`, and set `enabled = True`, then restart Nova:

```bash
cp Code/nova/modules/_template_piper_tts.py Code/nova/modules/piper_tts.py
```

Files starting with `_` are ignored by the loader. Every module uses the same
lifecycle: `setup(app)`, `start()`, `stop()`, and `status()`. Modules can call
`self.app.get_reply(...)` or `self.app.stream_chat_response(...)` to talk to
Nova.

## Project structure

```text
Code/
  main.py              main entry point and terminal chat loop
  server.py            import this: all easy named functions
  nova/
    config.py          environment settings, paths, and constants
    backend.py         high-level backend logic
    ollama.py          Ollama chat, streaming, and decision model
    memory.py          categorized memory storage and search
    mood.py            persistent mood and sentiment updates
    tts.py             Piper text-to-speech
    stt.py             Whisper speech-to-text
    html_server.py     web routes and static file server
    modules/           auto-discovered plug-in modules and templates
  static/              sci-fi HTML/CSS/JS interface
  examples/            runnable example scripts
  prompts/system_prompt.txt
  memories.json
  mood.json
DOCUMENTATION.md       full library reference
voices/                local Piper voice models (not committed)
```

## API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/state` | Model names, prompt, history, mood, pending updates |
| `GET` | `/api/mood` | Current mood and label |
| `GET` | `/api/memories` | Saved memories and category list |
| `POST` | `/api/chat` | Stream a chat reply as newline-separated JSON |
| `POST` | `/api/mood` | Set mood or adjust by `delta` |
| `POST` | `/api/reset` | Clear conversation history |
| `POST` | `/api/prompt` | Save a new system prompt |
| `POST` | `/api/memories` | Add a memory |
| `POST` | `/api/memories/delete` | Delete a memory |
| `POST` | `/api/voice/listen` | Record and transcribe with Whisper |
| `POST` | `/api/voice/speak` | Speak text aloud with Piper |

## Examples (Windows)

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install httpx ollama piper-tts faster-whisper
.\.venv\Scripts\python.exe Code\main.py
```

## Examples (Linux / Raspberry Pi)

```bash
sudo apt update
sudo apt install -y git python3-venv python3-pip alsa-utils
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install httpx ollama piper-tts faster-whisper
.venv/bin/python Code/main.py
```

On Windows, microphone recording uses the built-in MCI API and playback uses `winsound`.
On Linux, STT uses `arecord` and TTS uses `aplay` (from `alsa-utils`).
The default Piper voice is `voices/glados/glados_piper_medium.onnx`; change it
with the `NOVA_VOICE` environment variable.

## Voice chat

In the web interface:

- **MIC** records from the microphone with `Whisper_listen()` and sends the transcription.
- **VOICE: ON/OFF** speaks Nova's replies aloud with `Piper_speak()`.

From Python, use the named functions:

```python
server.Ollama_start()
server.Whisper_start()
server.Piper_start()

reply = server.Ollama_chat("Hello Nova")
server.Piper_speak(reply)

heard, reply = server.listen_and_reply("question.wav")
```

