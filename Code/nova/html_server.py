"""HTTP server: serves the web interface and exposes the Nova API routes.

This file only knows about web requests and responses. All chat, memory, mood,
and Ollama work is done by `backend`, so new interfaces (voice, camera, etc.)
can reuse the same backend without going through HTTP.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import backend, config, ollama

STATIC_DIR = config.STATIC_DIR

# Think of each GET/POST URL as a menu item:
#   GET  /               -> the web page
#   GET  /api/state      -> model names, prompt, history, mood
#   GET  /api/mood       -> current mood
#   GET  /api/memories   -> saved memories + category list
#   POST /api/chat       -> stream a chat reply (newline-separated JSON)
#   POST /api/mood       -> set mood or adjust it by a delta
#   POST /api/reset      -> clear conversation history
#   POST /api/prompt     -> save a new system prompt
#   POST /api/memories   -> add a memory
#   POST /api/memories/delete -> remove a memory
#   POST /api/voice/listen    -> record PC mic (VAD) + transcribe with Whisper
#   POST /api/voice/transcribe-> transcribe a browser-recorded base64 WAV clip
#   POST /api/voice/stop      -> stop Nova speech immediately (mic pressed)
#   GET  /api/voice/mic       -> microphone devices and STT status
#   POST /api/voice/mic       -> select PC mic / report browser mic recording
#   POST /api/voice/speak     -> speak text aloud with Piper
#   GET  /api/camera/status   -> camera status (OpenCV installed, open, index)
#   POST /api/camera/capture  -> capture with PC webcam (in RAM unless save:true)
#   POST /api/camera/save     -> save a base64 snapshot from the browser
#   GET  /captures/<file>     -> view a saved camera photo
#   GET  /api/blurts          -> new spontaneous blurts (?since=<last_id>)
#   POST /api/blurt           -> set blurt enabled/camera/interval or trigger one


class Handler(BaseHTTPRequestHandler):
    # HTTP/1.0 closes the connection after each request. That is simple and
    # works well with streaming responses from /api/chat.
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        # Override the default logger so requests show up in our server log.
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    # ---- response helpers ------------------------------------------------
    def send_json(self, payload, status=200):
        """Send a Python dict/list as a JSON HTTP response."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        # Headers tell the browser what kind of data follows and its size.
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        """Read the JSON request body, or return None if it is invalid."""
        # Content-Length is the number of bytes the browser sent.
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def serve_file(self, path, content_type):
        """Send a file from Code/static/ with the given Content-Type."""
        try:
            body = path.read_bytes()
        except OSError:
            self.send_json({"error": "Not found"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---- GET routes ------------------------------------------------------
    def do_GET(self):
        # urlparse splits "/api/state?x=1" into path "/api/state" and query.
        route = urlparse(self.path).path
        if route in ("/", "/index.html"):
            self.serve_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        elif route == "/style.css":
            self.serve_file(STATIC_DIR / "style.css", "text/css; charset=utf-8")
        elif route == "/app.js":
            self.serve_file(STATIC_DIR / "app.js", "text/javascript; charset=utf-8")
        elif route == "/api/state":
            self.send_json(backend.get_state_payload())
        elif route == "/api/mood":
            self.send_json(backend.get_mood_payload())
        elif route == "/api/memories":
            self.send_json(backend.get_memories_payload())
        elif route == "/api/camera/status":
            self.send_json(backend.get_camera_payload())
        elif route == "/api/voice/mic":
            self.handle_mic_status()
        elif route == "/api/blurts":
            query = parse_qs(urlparse(self.path).query)
            since = query.get("since", ["0"])[0]
            self.send_json(backend.get_blurts_payload(since=since))
        elif route.startswith("/captures/"):
            self.handle_capture_file(route[len("/captures/"):])
        else:
            self.send_json({"error": "Not found"}, 404)

    def handle_capture_file(self, filename):
        """Serve a saved photo from Code/captures/ safely (no path traversal)."""
        from pathlib import Path

        name = Path(filename).name
        if name != filename or not name.startswith("capture-"):
            self.send_json({"error": "Not found"}, 404)
            return
        ext = Path(name).suffix.lower()
        content_types = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
        content_type = content_types.get(ext)
        if not content_type:
            self.send_json({"error": "Not found"}, 404)
            return
        self.serve_file(config.CAPTURES_DIR / name, content_type)

    # ---- POST routes -----------------------------------------------------
    def do_POST(self):
        route = urlparse(self.path).path
        data = self.read_json()
        if data is None:
            self.send_json({"error": "Invalid JSON"}, 400)
            return

        if route == "/api/chat":
            # Streaming gets its own handler because it writes many responses.
            self.handle_chat(data)
        elif route == "/api/mood":
            # Accept either {"mood": 3} to set it or {"delta": 1} to nudge it.
            if "mood" in data:
                backend.set_mood(data.get("mood"))
            elif "delta" in data:
                backend.adjust_mood(data.get("delta"))
            else:
                self.send_json({"error": "Expected mood or delta"}, 400)
                return
            self.send_json({"ok": True, **backend.get_mood_payload()})
        elif route == "/api/reset":
            # New conversation, same prompt, memories, and mood.
            backend.reset_history()
            self.send_json({"ok": True})
        elif route == "/api/prompt":
            prompt = str(data.get("system_prompt", "")).strip()
            if not prompt:
                self.send_json({"error": "Prompt cannot be empty"}, 400)
                return
            backend.apply_system_prompt(prompt)
            self.send_json({"ok": True})
        elif route == "/api/memories":
            text = str(data.get("text", "")).strip()
            if not text:
                self.send_json({"error": "Memory cannot be empty"}, 400)
                return
            self.send_json(backend.add_memory(text, data.get("category")))
        elif route == "/api/memories/delete":
            text = str(data.get("text", "")).strip()
            self.send_json(backend.delete_memory(text))
        elif route == "/api/voice/listen":
            self.handle_listen(data)
        elif route == "/api/voice/speak":
            self.handle_speak(data)
        elif route == "/api/voice/transcribe":
            self.handle_transcribe(data)
        elif route == "/api/voice/stop":
            self.handle_voice_stop(data)
        elif route == "/api/voice/mic":
            self.handle_mic_configure(data)
        elif route == "/api/camera/capture":
            self.handle_camera_capture(data)
        elif route == "/api/camera/save":
            self.handle_camera_save(data)
        elif route == "/api/blurt":
            self.handle_blurt(data)
        else:
            self.send_json({"error": "Not found"}, 404)

    def handle_blurt(self, data):
        """Enable/disable blurts, change interval/camera mode, or trigger one."""
        try:
            self.send_json(backend.configure_blurt(data))
        except (ValueError, TypeError) as exc:
            self.send_json({"error": str(exc)}, 400)

    def handle_chat(self, data):
        text = str(data.get("message", "")).strip()
        images = data.get("images")
        has_images = isinstance(images, list) and len(images) > 0
        if not text and not has_images:
            self.send_json({"error": "Empty message"}, 400)
            return

        # Normal JSON is one big response. Chat streams instead, using NDJSON
        # (newline-delimited JSON): one small JSON object per line, for example
        #   {"delta": "Hello"}
        #   {"delta": " there!"}
        #   {"done": true}
        # The browser reads each line as it arrives so text appears live.
        # There is no Content-Length because we do not know the total size yet.
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def emit(obj):
            try:
                self.wfile.write((json.dumps(obj) + "\n").encode("utf-8"))
                # flush() pushes the bytes out right away instead of buffering.
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                # The browser closed the tab or cancelled; ignore it quietly.
                pass

        # Imported here (not at the top) because server.py imports this file.
        # The main chat loop uses the simple Arduino-style Ollama_stream()
        # function from server.py, which handles mood, memory, and history.
        import server

        try:
            for piece in server.Ollama_stream(text, images=images):
                emit({"delta": piece})
        except Exception as exc:
            emit({"error": str(exc)})
            return
        emit({"done": True})

    def handle_camera_capture(self, data):
        """Capture from the PC webcam. RAM-only unless `{"save": true}`."""
        index = data.get("index")
        try:
            if index is not None:
                index = int(index)
        except (TypeError, ValueError):
            index = None
        try:
            if data.get("save"):
                self.send_json(backend.capture_camera_photo(index=index))
            else:
                self.send_json(backend.capture_camera_image_base64(index=index))
        except Exception as exc:
            self.send_json({"error": f"Camera capture failed: {exc}"}, 503)

    def handle_camera_save(self, data):
        """Save a browser snapshot (base64 JPEG/PNG) to Code/captures/."""
        image = data.get("image", "")
        try:
            self.send_json(backend.save_camera_photo(image))
        except Exception as exc:
            self.send_json({"error": f"Could not save image: {exc}"}, 400)

    def handle_listen(self, data):
        """Record from the PC microphone and return the Whisper transcription.

        Uses voice-activity detection by default (`vad: true`) so recording
        starts on speech and stops after a pause instead of a blind 5s window.
        """
        try:
            seconds = float(data.get("seconds", 5))
        except (TypeError, ValueError):
            seconds = 5.0
        seconds = max(1, min(30, seconds))
        try:
            max_seconds = float(data.get("max_seconds", 20))
        except (TypeError, ValueError):
            max_seconds = 20.0
        max_seconds = max(2, min(60, max_seconds))
        vad = data.get("vad", True)
        device = data.get("device")
        try:
            silence_seconds = float(data.get("silence_seconds", 1.2))
        except (TypeError, ValueError):
            silence_seconds = 1.2
        try:
            start_timeout = float(data.get("start_timeout", 8))
        except (TypeError, ValueError):
            start_timeout = 8.0

        import server

        server._Mic_mark_pressed()
        try:
            text = server.Whisper_listen(
                seconds=seconds,
                device=device,
                vad=bool(vad),
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                start_timeout=start_timeout,
            )
        except Exception as exc:
            message = str(exc)
            if "cancelled" in message.lower():
                self.send_json({"ok": True, "text": "", "empty": True, "cancelled": True})
                return
            status = 409 if "already recording" in message.lower() else 503
            self.send_json({"error": f"Voice input failed: {message}"}, status)
            return
        self.send_json({"ok": True, "text": text, "empty": not bool(text)})

    def handle_transcribe(self, data):
        """Transcribe a browser-recorded base64 WAV clip (16-bit PCM WAV)."""
        import base64
        import binascii
        import os
        import tempfile

        encoded = str(data.get("audio") or "").strip()
        if not encoded:
            self.send_json({"error": "Missing audio data"}, 400)
            return
        if encoded.startswith("data:"):
            _header, _sep, encoded = encoded.partition(",")
        if len(encoded) > 24 * 1024 * 1024:
            self.send_json({"error": "Recording is too large (max ~18 MB)."}, 413)
            return
        try:
            raw = base64.b64decode("".join(encoded.split()), validate=True)
        except (binascii.Error, ValueError):
            self.send_json({"error": "Audio is not valid base64."}, 400)
            return
        if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
            self.send_json({"error": "Expected a WAV audio recording."}, 400)
            return

        import server

        server._Mic_mark_pressed()
        tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp_path = tmp.name
        try:
            tmp.write(raw)
            tmp.close()
            language = data.get("language")
            text = server.Whisper_transcribe(tmp_path, language=language)
        except Exception as exc:
            self.send_json({"error": f"Speech recognition failed: {exc}"}, 503)
            return
        finally:
            try:
                tmp.close()
            except Exception:
                pass
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        self.send_json({"ok": True, "text": text, "empty": not bool(text)})

    def handle_voice_stop(self, _data):
        """Stop any speaking and cancel queued speech (user pressed MIC)."""
        import server

        server.Piper_stop_speaking()
        self.send_json({"ok": True})

    def handle_mic_status(self):
        """Return microphone devices and STT status for diagnostics."""
        import server

        self.send_json({"ok": True, **server.Whisper_mic_status()})

    def handle_mic_configure(self, data):
        """Select a PC microphone or report browser mic recording state."""
        import server
        from . import stt

        if "device" in data:
            try:
                stt.set_mic_device(data.get("device"))
            except ValueError as exc:
                self.send_json({"error": str(exc)}, 400)
                return
        if "recording" in data:
            active = bool(data.get("recording"))
            stt.set_browser_mic_active(active)
            if active:
                # User started talking: stop any Nova speech immediately so
                # it neither talks over the user nor gets recorded by the mic.
                server.Piper_stop_speaking()
        if data.get("cancel"):
            stt.cancel_recording()
            stt.set_browser_mic_active(False)
            server.Piper_stop_speaking()
        self.send_json({"ok": True, **stt.Whisper_mic_status()})

    def handle_speak(self, data):
        """Speak text through the robot speakers using Piper."""
        text = str(data.get("text", "")).strip()
        if not text:
            self.send_json({"error": "Text cannot be empty"}, 400)
            return

        import server
        from . import stt

        if stt.is_mic_active() and not data.get("force"):
            # Never talk over an active microphone recording.
            self.send_json({"ok": True, "skipped": True, "reason": "mic active"})
            return

        try:
            server.Piper_speak(text)
        except Exception as exc:
            self.send_json({"error": f"Voice output failed: {exc}"}, 503)
            return
        self.send_json({"ok": True})


def create_server():
    """Create the threaded HTTP server without starting its loop.

    ThreadingHTTPServer handles each request in its own thread, so the page can
    keep polling mood/memories while a chat reply is still streaming.
    """
    return ThreadingHTTPServer((config.HOST, config.PORT), Handler)


def run_server():
    """Serve the Nova interface until interrupted."""
    server = create_server()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
        ollama.Ollama_stop()
