r"""Create a WAV file with Piper text-to-speech.

Run:
    .\.venv\Scripts\python.exe Code\examples\tts_example.py
    .\.venv\Scripts\python.exe Code\examples\tts_example.py "Hello from Nova"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def main():
    text = "Hello! This is Nova speaking with Piper text to speech."
    if len(sys.argv) > 1:
        text = " ".join(sys.argv[1:])

    output = Path(__file__).resolve().parent / "nova_tts_output.wav"
    print("Saving speech to:", output)
    # play=False means: make the file, but do not play it through speakers.
    server.Piper_speak(text, output_path=output, play=False)
    print("Done.")


if __name__ == "__main__":
    main()
