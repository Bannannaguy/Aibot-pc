# Nova Research Notes

Working notes from troubleshooting and improving Nova's voice, memory, and mood
features. See `DOCUMENTATION.md` for the full user/developer reference and
`README.md` for setup instructions.

## 1. Voice model files and git

**Goal:** Keep large Piper voice models out of version control.

`.gitignore` contains:

```gitignore
# Piper voice models (large binary files)
voices/
*.onnx
*.onnx.json
```

This ignores the local `voices/` folder and any Piper `.onnx` model or matching
`.onnx.json` config file even if stored elsewhere. The GLaDOS voice files remain
untracked.

## 2. Microphone recording (Windows MCI)

### What changed

`Code/nova/stt.py` records through the built-in Windows MCI API (`winmm.dll`)
instead of adding a Python audio package. Fixes made during troubleshooting:

- Save recordings using a **double-quoted absolute path**. MCI treats single
  quotes as part of the filename on Windows.
- Remove any pre-existing file at the output path before calling `save`.
- Use a unique MCI alias per recording (`novamic<pid><thread-id>`) so overlapping
  requests cannot collide.
- Request the full 16 kHz mono 16-bit PCM format explicitly:
  `bitspersample 16 samplespersec 16000 channels 1 bytespersec 32000 alignment 2`.
- Check the captured WAV for actual sound after recording. If the peak absolute
  sample is below `0.001`, raise a clear error instead of sending silence to
  Whisper:

  > Microphone captured only silence. Check that the correct input device is
  > selected in Windows Sound settings and that it is not muted, then try again.

- Best-effort `close` cleanup so a failed recording does not leave the device
  open.

### Test findings on the development PC

- Windows exposed one `waveIn` device:
  `Microphone Array (AMD Audio Device)`, 2 channels, supporting standard PCM
  formats.
- The active capture endpoint was `Microphone Array (AMD Audio Device)`.
  Windows microphone privacy was set to Allow for desktop apps, the device was
  unmuted, and input volume was around 0.816.
- MCI format behavior was inconsistent:
  - `open new type waveaudio` with **no** format set produced 11025 Hz, 8-bit,
    mono WAV.
  - Setting only a partial format could fail with MCI error 328 (*"No wave device
    is installed that can record files in the current format"*).
  - Setting all of `bitspersample`, `samplespersec`, `channels`, `bytespersec`,
    and `alignment` allowed 16 kHz mono 16-bit recording to succeed.
  - Some formats (for example 48 kHz mono in one test) failed with MCI error 322
    (*all wave devices for that format are in use*).
- Direct `waveIn` API tests succeeded at 16 kHz mono/stereo, 44.1 kHz stereo, and
  48 kHz stereo, but the captured signal was still very quiet/near-silence on
  the test machine (peaks around 0.0001–0.011 depending on format).
- Conclusion: the Python/MCI recording code now reports format and silence
  problems clearly. Persistent silence on this PC appears to be a device,
  driver, or physical microphone input issue rather than a WAV/Whisper bug.
  Follow-up on a real microphone: check Windows **Sound settings → Input**, make
  sure the correct device is selected as default, unmute/raise its level, check
  hardware mute keys/switches, and test with Windows Voice Recorder.

## 3. Piper TTS glitches

### Findings

- The existing `synthesize_wav()` path already lets Piper write the WAV header
  with the voice's real sample rate (commonly 22050 Hz). There was no hardcoded
  wrong sample-rate header to fix in that path.
- Speech glitches were more likely caused by non-spoken text reaching Piper:
  mood tags such as `[+2/5]`, bracketed mood labels, markdown emphasis symbols,
  and stray formatting characters.

### What changed

`Code/nova/tts.py` adds `clean_text_for_speech(text)` and runs it before both
`voice.synthesize_wav(...)` and `synthesize_to_bytes(...)`:

- Removes mood tags like `[0/5]`, `[+2/5]`, `[-1/5]`, and bracketed mood labels.
- Removes markdown characters (`*`, `_`, `#`, backticks, `~`).
- Collapses repeated whitespace and trims.

Verified output: cleaned text has no mood/markdown artifacts, and generated WAVs
remain 22050 Hz mono 16-bit as written by Piper.

## 4. Mood adjustment

### Problem

Mood only changed for a small hardcoded keyword list. Friendly phrases such as
"you are my favorite robot" or "10/10 poem" did not move it, and the README
claimed a decision model handled mood when no such code was wired up.

### Changes

- `Code/nova/mood.py`
  - Added score-style praise detection (`10/10`, `100/100` → `+2`).
  - Added `classify_mood_delta()` using the small Ollama decision model for
    messages the fast keyword rules return `0` for.
  - Added `MOOD_SYSTEM_PROMPT` with positive/negative/neutral examples.
- `Code/nova/backend.py`
  - When the heuristic returns `0`, a background thread runs the model
    sentiment classification and adjusts mood if positive/negative.
  - Pending background jobs are tracked in `pending_updates`; the web UI already
    polls `/api/mood` until background work finishes.
- `Code/nova/config.py` and `Code/prompts/system_prompt.txt`
  - Updated mood wording so Nova may talk about how it feels naturally when
    asked, while still not reading out the bracketed numeric mood/label verbatim.

### Verified behavior

| Message | Result |
| --- | --- |
| `10/10 poem` | `+2` heuristic |
| `you are so cool` | `+1` heuristic |
| `that was really good` | `+1` heuristic |
| `you are my favorite robot` | `+1` via decision model |
| `sorry i was rude` | `-1` via decision model |
| `i am going to the store` | `0` neutral |
| `draw a picture of a cat` | `0` neutral |
| `you are stupid` | `-2` heuristic |

End-to-end background test: a positive message with no keyword match changed
mood from `0` to `+1` and returned `pending_updates` to `0`.

## 5. Decision model: `qwen2.5:0.5b` → `qwen3.5:0.8b`

### Why

`qwen2.5:0.5b` was unreliable at sentiment/memory JSON classification and often
returned `neutral` for clear praise. A slightly larger 0.8B model improves
instruction following while remaining small enough for background work.

### Changes

- Default `DECISION_MODEL` is now `qwen3.5:0.8b` (still overridable with
  `NOVA_DECISION_MODEL`).
- Pulled `qwen3.5:0.8b` locally with `ollama pull qwen3.5:0.8b`.
- Updated `README.md`, `DOCUMENTATION.md`, and `RELEASE_NOTES.md` references.

### Important implementation detail

`qwen3.5` is reasoning-capable. By default it puts chain-of-thought in a separate
`thinking` field and can leave `content` empty, so `ask_json_model()` saw empty
JSON. The fix is to pass `think=False` on decision-model calls in
`Code/nova/ollama.py`. With `think=False` the model returns JSON in `content`.

## 6. Memory categorization: "everything goes to personal"

### Problem

The old category logic trusted the small model's category directly and had very
broad keyword matches. Ambiguous messages, commands, and reactions were being
saved or lumped into `personal` (for example "write a poem about sonic the
hedghog" → `personal`).

### Changes in `Code/nova/memory.py`

- **Skip non-facts earlier:** questions, direct commands/requests (for example
  "write a poem...", "draw...", "tell me..."), pure reactions ("that was really
  good", "exactly", "lol"), score-only messages ("10/10"), and insults are not
  saved.
- **Tighter category heuristics:** separate regexes for `short_term`, `routine`,
  `preferences`, and `personal` steps with clearer patterns:
  - preferences require first-person like/love/hate/prefer/favorite or allergic;
  - personal covers name, location, family, pets, job, age, health, etc.;
  - plural relatives/pets are handled (`i have two brothers`, `my dogs...`);
  - job detection only matches common role words rather than any `i am a <word>`
    phrase, avoiding "i am a little tired" becoming `personal`.
- **Model categories are validated:** `resolve_memory_category()` only trusts a
  model-provided category when the text has a matching lexical signal for that
  category; otherwise it falls back to `general`. Keyword signals take priority.
- **Clearer decision prompt:** compact instructions and few-shot examples for
  the 0.8B decision model, with explicit "use general unless it clearly matches".
- **Ambiguous messages only:** clear facts save instantly via heuristics; only
  leftovers go to the decision model in the background.

### Verified behavior

| Message | Saved? | Category |
| --- | --- | --- |
| `my name is Tyler` | yes | `personal` |
| `i live in ohio` | yes | `personal` |
| `i have two brothers` | yes | `personal` |
| `i am a nurse` | yes | `personal` |
| `my dogs are named Max and Luna` | yes | `personal` |
| `i like tea` | yes | `preferences` |
| `i prefer dark mode` | yes | `preferences` |
| `i go to the gym every morning` | yes | `routine` |
| `i would like pizza tonight` | yes | `short_term` |
| `write a poem about sonic the hedghog` | no | `general` |
| `10/10 poem. Now tell me...` | no | `general` |
| `that was relly good` | no | `general` |
| `exactly` | no | `general` |
| `qwicc conectors` | no (model) | `general` |
| `you are running on a laptop` | no (model) | `general` |
| `i am a little tired` | no (model) | `general` |

Note: `qwen3.5:0.8b` sometimes answers more conservatively about whether a bare
phrase is a "lasting fact about the user"; that is why clear commands/reactions
are filtered by heuristics first and only genuinely ambiguous messages reach the
model.

## 7. Files touched

- `.gitignore` — voice model patterns (already present/confirmed).
- `Code/nova/stt.py` — MCI recording fixes and silence detection.
- `Code/nova/tts.py` — speech text sanitization before Piper.
- `Code/nova/mood.py` — score praise heuristic + decision-model mood classifier.
- `Code/nova/backend.py` — background mood update job and mood prompt mention.
- `Code/nova/ollama.py` — `think=False` for decision-model JSON calls.
- `Code/nova/config.py` — `qwen3.5:0.8b` default and updated fallback prompt.
- `Code/nova/memory.py` — stricter categories, skip rules, validated model output.
- `Code/prompts/system_prompt.txt` — allowed natural mood mention.
- `README.md`, `DOCUMENTATION.md`, `RELEASE_NOTES.md`, `RESEARCH_NOTES.md` — docs.

## 8. Remaining follow-ups

- Microphone capture on the development PC still produced near-silent samples
  even via direct Windows `waveIn` calls; verify with a known-good microphone or
  Windows Voice Recorder and adjust Windows input level/device selection.
- `qwen3.5:0.8b` uses more RAM/disk than `qwen2.5:0.5b`; if the machine is tight
  on memory, set `NOVA_DECISION_MODEL` back to a smaller model (and keep
  `think=False`).
- Optional cleanup: remove the old model if no longer needed:
  `ollama rm qwen2.5:0.5b`.
