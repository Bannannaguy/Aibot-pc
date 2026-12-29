r"""Camera example: capture a photo in memory and optionally save or ask Nova.

Run:
    .\.venv\Scripts\python.exe Code\examples\camera_example.py
    .\.venv\Scripts\python.exe Code\examples\camera_example.py --save
    .\.venv\Scripts\python.exe Code\examples\camera_example.py --ask

By default nothing is written to disk: the photo stays in RAM as base64 JPEG.
`--save` also writes a timestamped `capture-*` photo to Code/captures/ (those
auto-named files are auto-deleted after NOVA_CAPTURE_MAX_AGE seconds or beyond
NOVA_CAPTURE_KEEP photos).
`--ask` sends the photo to Ollama and speaks the reply (requires a
vision-capable NOVA_MODEL).
"""

import sys
from pathlib import Path

# Add Code/ so `import server` works from the examples folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def main():
    save_file = "--save" in sys.argv
    print("Taking a photo (RAM only%s)..." % (", also saving file" if save_file else ""))
    try:
        b64 = server.Camera_capture_base64()
        saved_path = server.Camera_capture() if save_file else None
    except Exception as exc:
        print(f"Camera failed: {exc}")
        return

    print(f"Captured {len(b64)} base64 characters in memory (no file needed).")
    if saved_path is not None:
        print("Saved copy:", saved_path)

    if "--ask" in sys.argv:
        print("Starting Ollama...")
        if not server.Ollama_start():
            print("Ollama is not ready. Is it installed and running?")
            return
        reply = server.Ollama_chat("Describe what you see in this photo.", images=[b64])
        print("Nova:", reply)
        try:
            server.Piper_speak(reply)
        except Exception as exc:
            print(f"(Skipping speech: {exc})")


if __name__ == "__main__":
    main()
