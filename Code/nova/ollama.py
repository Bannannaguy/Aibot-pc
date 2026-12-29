"""Ollama client: chat streaming, decision-model JSON calls, and warm-up.

Easy named functions in this file:
    Ollama_start()  -> make sure Ollama is running and load the chat model
    Ollama_stop()   -> unload Nova models from memory (does not stop Ollama)
"""

import atexit
import json
import re
import shutil
import subprocess
import time

import httpx
import ollama

from . import config

# Reuse one HTTP connection pool so each chat request doesn't pay for a new
# TCP connection to Ollama, and fail fast if Ollama isn't reachable.
# The timeout allows up to 300 seconds for a reply, but only 5 seconds to
# connect (so a stopped Ollama server fails quickly).
client = ollama.Client(
    host=config.OLLAMA_HOST,
    timeout=httpx.Timeout(300.0, connect=5.0),
)

# Tracks whether Nova has loaded a model into Ollama during this process, so
# shutdown only unloads models once (not again for a script that already did).
_loaded = False


def parse_json_object(content):
    """Parse a JSON object from model output, tolerating code fences/text.

    Small models sometimes wrap JSON in ```json ... ``` or add a sentence
    before/after it. This function tries strict JSON first, then extracts the
    outer { ... } part.
    """
    if not content:
        return None
    text = str(content).strip()
    if text.startswith("```"):
        # Remove markdown code fences if the model added them.
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start : end + 1])
            return data if isinstance(data, dict) else None
        except ValueError:
            pass
    return None


def stream_chat(messages):
    """Yield text chunks from the main Nova chat model.

    This is a Python generator: each `yield` hands one piece of the reply to
    the caller as soon as Ollama sends it, so the web page can show text while
    the model is still writing.
    """
    payload = {
        "model": config.MODEL,
        "messages": messages,
        "think": False,
        "stream": True,
        "keep_alive": config.KEEP_ALIVE,
        "options": config.MODEL_OPTIONS,
    }
    global _loaded
    stream = client.chat(**payload)
    _loaded = True
    for chunk in stream:
        delta = chunk.get("message", {}).get("content", "")
        if delta:
            yield delta


def ask_json_model(system_prompt, user_prompt):
    """Ask the decision model for a JSON response, returning None on failure."""
    try:
        response = client.chat(
            model=config.DECISION_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format="json",
            # Disable "thinking" output on reasoning-capable decision models
            # (qwen3.5 puts its reasoning in a separate field and otherwise
            # leaves the JSON content empty).
            think=False,
            keep_alive=config.KEEP_ALIVE,
            options=config.DECISION_OPTIONS,
        )
    except Exception as exc:
        print(f"Warning: memory decision model failed: {exc}")
        return None
    global _loaded
    _loaded = True
    content = response.get("message", {}).get("content", "")
    data = parse_json_object(content)
    if data is None:
        print(f"Warning: memory decision model returned invalid JSON: {content!r}")
    return data


def warm_up_model():
    """Preload the chat model into Ollama so the first reply is fast.

    Returns True if the model loaded, or False if Ollama could not be reached.
    """
    try:
        # Generating one token with an empty prompt forces Ollama to load the
        # model now instead of waiting for the user's first message.
        client.generate(
            model=config.MODEL,
            prompt="",
            keep_alive=config.KEEP_ALIVE,
            options={**config.MODEL_OPTIONS, "num_predict": 1},
        )
        global _loaded
        _loaded = True
        print(f"Model {config.MODEL} is loaded and ready.")
        return True
    except Exception as exc:
        print(f"Warning: could not preload {config.MODEL} from Ollama: {exc}")
        return False


# ---- Simple Arduino-style named functions ----------------------------------
def _ollama_is_running():
    """Return True if the Ollama server answers, False otherwise."""
    try:
        # client.list() asks Ollama for its installed models. If Ollama is not
        # running, this raises an exception and we return False.
        client.list()
        return True
    except Exception:
        return False


def _launch_ollama_server():
    """Start `ollama serve` in the background if the command is installed."""
    ollama_program = shutil.which("ollama")
    if not ollama_program:
        print("Warning: 'ollama' command was not found on PATH.")
        return False

    print("Starting Ollama server in the background...")
    try:
        # Popen starts a program without waiting for it to finish. Sending its
        # output to DEVNULL hides noisy logs. Windows creation flags detach it
        # so it keeps running after this Python script ends.
        creationflags = 0
        creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        creationflags |= getattr(subprocess, "DETACHED_PROCESS", 0)
        creationflags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
        popen_kwargs = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if creationflags:
            popen_kwargs["creationflags"] = creationflags
        subprocess.Popen([ollama_program, "serve"], **popen_kwargs)
        return True
    except OSError as exc:
        print(f"Warning: could not start Ollama: {exc}")
        return False


def Ollama_start(wait_seconds=15):
    """Make sure Ollama is running and load Nova's chat model.

    Call this once at the start of a script:

        import server
        server.Ollama_start()

    Returns True if Ollama is ready, or False if it could not start.
    """
    if not _ollama_is_running():
        if not _launch_ollama_server():
            return False
        # Wait for the background server to open its port. Check every half
        # second until `wait_seconds` runs out.
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if _ollama_is_running():
                break
            time.sleep(0.5)
        else:
            print(f"Warning: Ollama did not respond after {wait_seconds} seconds.")
            return False

    # Ask Ollama to load the chat model into RAM now so the first chat is fast.
    return warm_up_model()


def Ollama_stop():
    """Unload Nova's models from Ollama memory.

    This does not shut down the Ollama service; it only frees RAM. The next
    chat request or Ollama_start() loads the model again.

    Returns True if both models unloaded without errors.
    """
    global _loaded
    all_ok = True
    # keep_alive=0 tells Ollama "do not keep this model loaded after this call".
    for model_name in (config.MODEL, config.DECISION_MODEL):
        try:
            client.generate(
                model=model_name,
                prompt="",
                keep_alive=0,
                options={"num_predict": 1},
            )
        except Exception as exc:
            print(f"Warning: could not unload {model_name}: {exc}")
            all_ok = False
    _loaded = False
    if all_ok:
        print("Ollama models unloaded from memory.")
    return all_ok


def _unload_on_exit():
    """Unload Nova's Ollama models when the Python process finishes."""
    if _loaded:
        Ollama_stop()


# Runs on normal exit, Ctrl+C, sys.exit(), or an uncaught exception.
atexit.register(_unload_on_exit)


# Lowercase aliases for people who prefer Python snake_case names.
ollama_start = Ollama_start
ollama_stop = Ollama_stop
