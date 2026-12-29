r"""Camera example: take a photo and optionally ask Nova about it.

Run:
    .\.venv\Scripts\python.exe Code\examples\camera_example.py
    .\.venv\Scripts\python.exe Code\examples\camera_example.py --ask

`--ask` sends the photo to Ollama and speaks the reply (requires a
vision-capable NOVA_MODEL).
"""

import base64
import sys
from pathlib import Path

# Add Code/ so `import server` works from the examples folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def main():
    print("Taking a photo...")
    try:
        path = server.Camera_capture()
    except Exception as exc:
        print(f"Camera failed: {exc}")
        return
    print("Saved photo:", path)

    if "--ask" in sys.argv:
        print("Starting Ollama...")
        if not server.Ollama_start():
            print("Ollama is not ready. Is it installed and running?")
            return
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        reply = server.Ollama_chat("Describe what you see in this photo.", images=[b64])
        print("Nova:", reply)
        try:
            server.Piper_speak(reply)
        except Exception as exc:
            print(f"(Skipping speech: {exc})")


if __name__ == "__main__":
    main()
