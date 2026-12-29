r"""Nova main entry point.

Run (Windows PowerShell):
    .\.venv\Scripts\python.exe Code\main.py

Then open http://127.0.0.1:8765 in a browser.

This is the main program loop. It only calls the simple Arduino-style
functions from `server.py`.
"""

import sys
from pathlib import Path

# Add Code/ to Python's import path so `import server` works from any folder.
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

# `server` gives us all the easy functions: Ollama_start(), Server_start(), etc.
import server  # noqa: E402

# Declare each module explicitly here instead of auto-starting every module file.
from nova.modules.blurt import MODULE as blurt_module  # noqa: E402
from nova.modules.camera import MODULE as camera_module  # noqa: E402


def take_text():
    """Take one line of text from the user."""
    return input("You: ").strip()


def send_text(text):
    """Send text to Ollama and return the reply."""
    return server.Ollama_chat(text)


def print_reply(reply):
    """Print Nova's reply."""
    print(f"Nova: {reply}")


def mic_pressed():
    """Return True once if the MIC button was pressed, then reset."""
    return server.Mic_pressed()


def take_speech():
    """Record from the microphone (voice-activated) and return the text."""
    print("Listening... (speak now; recording stops after a short pause)")
    return server.Whisper_listen(vad=True)


def speak_reply(reply):
    """Speak Nova's reply out loud."""
    return server.Piper_speak(reply)


# Keep the old name as a simple alias.
feed_text = send_text


def chat_loop():
    """Simple loop: start Ollama, take text or speech, send it, reply.

    Type a message and press Enter to chat, type `v` (or `mic`) to speak into
    the microphone, or type `quit` / press Ctrl+C to exit. Silence or mic
    errors never close the chat session.
    """
    server.Ollama_start()
    server.Whisper_start()
    server.Piper_start()
    try:
        while True:
            try:
                use_voice = mic_pressed()
                if not use_voice:
                    typed = take_text()
                    lowered = typed.lower()
                    if lowered in ("quit", "exit", "q"):
                        break
                    use_voice = lowered in ("v", "/v", "mic", "voice", "/voice")
                    text = "" if use_voice else typed
                else:
                    text = ""
                if use_voice:
                    try:
                        text = take_speech()
                    except RuntimeError as exc:
                        print(f"Mic: {exc}")
                        continue
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not text:
                if not use_voice:
                    # Blank Enter just shows a fresh prompt again.
                    continue
                print("Didn't catch that — try speaking a little louder or closer.")
                continue
            reply = send_text(text)
            print_reply(reply)
            speak_reply(reply)
    finally:
        # Free Ollama RAM and stop any audio when the chat session ends.
        server.Piper_stop_speaking()
        server.Ollama_stop()


def main():
    """Start the Nova web interface and keep it running until Ctrl+C."""
    # Prepare saved state and the web server.
    web_server = server.Server_start()

    # Make sure Ollama is running and load the chat model.
    server.Ollama_start()

    # Start each declared module individually (setup + start, in this order).
    server.Module_start(camera_module)
    server.Module_start(blurt_module)

    # Load speech-to-text (Whisper) and text-to-speech (Piper).
    server.Whisper_start()
    server.Piper_start()

    # Keep handling web requests until the user presses Ctrl+C.
    try:
        server.Server_serve(web_server)
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        # Stop the declared modules in reverse order.
        server.Module_stop(blurt_module)
        server.Module_stop(camera_module)
        server.Server_stop(web_server)
        # Release the chat and decision models from Ollama RAM on exit.
        server.Ollama_stop()


# This check is true only when this file is run directly, not when imported.
if __name__ == "__main__":
    if "--chat" in sys.argv:
        chat_loop()
    else:
        main()
