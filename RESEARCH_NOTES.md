# Nova Research Notes

Working notes from troubleshooting and improving Nova's voice, memory, mood,
camera, and blurt features. See `DOCUMENTATION.md` for the full user/developer
reference and `README.md` for setup instructions.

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

## 2. Microphone recording (Windows `waveIn`, replacing MCI)

### Current implementation (native `waveIn*`)

`Code/nova/stt.py` now records directly through the Win32 `waveIn*` API in
`winmm.dll` (`ctypes`), not MCI. Reasons for replacing MCI:

- MCI `mciSendString` commands (`record`, `stop`, `save`) are synchronous and
  awkward to cancel or coordinate across threads, and format strings were
  finicky (partial format specs failed with error 328 or fell back to 11025 Hz
  8-bit WAV).
- Direct `waveInOpen` + 12 queued 50 ms `WAVEHDR` buffers give deterministic
  16-bit PCM blocks, sub-second responsiveness for voice-activity detection,
  non-blocking cancellation between blocks, and clean `waveInReset`/`waveInClose`
  cleanup in `finally` with no file locks held by MCI.

Key behaviors added in `stt.py`:

- **Format fallbacks:** tries 16 kHz mono, 44.1 kHz mono/stereo, 48 kHz
  mono/stereo 16-bit PCM; if a chosen device will not open any of them, falls
  back to Windows default input before raising a descriptive `RuntimeError`.
- **Mono channel selection & resampling:** keeps the loudest-RMS channel per
  50 ms block on multi-channel arrays (avoids phase cancellation from naive
  averaging) and resamples 44.1/48 kHz to 16 kHz.
- **DC removal and gain normalization:** subtracts the mean DC offset; speech
  RMS (mean of loudest 20% of 50 ms frames) is normalized toward 0.12 with gain
  capped at 80x for recordings (50x for files) and peak-limited to 0.92 so it
  never clips.
- **Silence / dead-mic guard:** recordings with peak `< 0.0004` (~13 LSBs) raise
  a clear `RuntimeError` telling the user how to fix Windows Sound > Input
  (device choice, volume 80–100, Microphone Boost, mute, desktop privacy).
  Previously the threshold was `0.001`, which rejected usable quiet mics; DC
  removal before peak checking stops DC offset from masquerading as speech.
- **Voice-activity detection (VAD):** `Whisper_listen` defaults to `vad=True`.
  ~350 ms pre-roll prevents clipped first syllables; adaptive noise floor with
  a threshold of `max(0.0012, min(0.03, noise_rms * 2.8))` and 3 consecutive-ish
  blocks (~150 ms leaky counter) triggers speech start; stops after
  `NOVA_MIC_SILENCE_SECONDS` (1.2 s default) of quiet with hysteresis, caps at
  `NOVA_MIC_MAX_SECONDS` (20 s), and raises a helpful `RuntimeError` if speech
  never starts within `NOVA_MIC_START_TIMEOUT` (8 s).
  `Whisper_record(seconds=5)` keeps fixed-length recording (`vad=False`).
- **Concurrency and cancellation:** non-blocking `_record_lock` rejects overlap
  (HTTP 409 from `/api/voice/listen`); `_cancel_event` (`Whisper_cancel_recording`
  or `POST /api/voice/mic {"cancel": true}`) stops capture promptly and never
  writes a cancelled file; `listen()` and `/api/voice/transcribe` delete their
  temporary WAVs in `finally`.
- **Browser mic tracking:** `set_browser_mic_active(True)` records a 45 s TTL so
  blurts and `/api/voice/speak` defer to an active browser mic without risking a
  permanently stuck flag if a tab crashes.

### Historical MCI findings (before the `waveIn` rewrite)

For reference, the original MCI recorder used `open new type waveaudio` with a
unique alias (`novamic<pid><thread-id>`), double-quoted absolute save paths,
full PCM format fields (`bitspersample 16 samplespersec 16000 channels 1
bytespersec 32000 alignment 2`), and post-save silence checks. Its quirks on
Windows were:

- `open new type waveaudio` with **no** format set produced 11025 Hz, 8-bit,
  mono WAV.
- Setting only a partial format failed with MCI error 328 (*"No wave device
  is installed that can record files in the current format"*).
- Some formats (for example 48 kHz mono in one test) failed with MCI error 322
  (*all wave devices for that format are in use*).
- MCI worked for opening/saving files, but silence detection, cross-thread stop,
  and format selection were all less predictable than `waveIn`.

### Test findings on the development PC (still relevant for hardware silence)

- Windows exposes one `waveIn` device:
  `Microphone Array (AMD Audio Device)`, 2 channels, supporting standard PCM
  formats.
- The active capture endpoint was `Microphone Array (AMD Audio Device)`.
  Windows microphone privacy was set to Allow for desktop apps, the device was
  unmuted (volume ~0.816–0.82 measured via Core Audio `IAudioEndpointVolume`),
  yet captured samples contained only `-1/0/+1` dither (peak ~3e-5, i.e.
  `< 0.0004`) in real-time tests. Earlier format tests saw peaks around
  0.0001–0.011 depending on format.
- Conclusion: Nova now detects this condition reliably and raises an actionable
  message instead of feeding near-silence to Whisper. Persistent near-silence on
  this specific PC is a device, driver, hardware mute, or physical mic issue
  rather than a WAV/Whisper bug. Fixes to try: another microphone (via the UI
  mic dropdown, `NOVA_MIC_DEVICE`, or `Whisper_set_mic_device`), Windows
  **Sound → Input** volume/Boost, hardware mute keys/switches, or Windows Voice
  Recorder as a baseline check.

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

## 7. Text-to-speech playback (`waveOut*`, replacing `winsound` and MCI)

### What went wrong with `winsound` and MCI playback

On this PC's Windows audio stack, cross-thread stopping was unreliable:

- Synchronous `winsound.PlaySound(..., SND_FILENAME)` and even
  `winsound.PlaySound(None, 0)` blocked for **~4–7.5 seconds** behind internal
  `winmm` locks when another thread was inside playback.
- MCI `play`/`stop`/`close` either blocked, deadlocked across threads, or held
  locks on the temporary WAV file so cleanup failed.

### Why `waveOut*` works

`Code/nova/tts.py` opens a `HWAVEOUT` handle per utterance with
`waveOutOpen(..., CALLBACK_NULL)`, prepares one header for the PCM payload,
writes it with `waveOutWrite`, and polls `hdr.dwFlags & WHDR_DONE` every 30 ms.

- `stop_speaking()` increments `_stop_generation` under `_gen_lock` and calls
  `waveOutReset(_active_waveout)` immediately — measured **~11–16 ms** from
  another thread, and the file lock is released cleanly.
- `_speak_lock` serializes synthesis and playback across threads. A stop
  generation counter captured before acquiring `_speak_lock` causes queued
  utterances to be skipped rather than spoken late after a barge-in.
- Playback has a hard deadline of `clip_duration + 6.0s`: if a Windows speaker
  endpoint is disconnected/stalled and never sets `WHDR_DONE`, Nova logs a
  warning and exits `play_wav` instead of hanging a chat worker forever. Its
  `finally` block always calls `waveOutReset`, `waveOutUnprepareHeader`, and
  `waveOutClose` (so temp WAV files can be deleted immediately).
- `Piper_speak` returns the `Path` only when `output_path` was supplied; temporary
  playback WAVs are deleted in `finally`. `Piper_stop_speaking` is exposed in
  `server.py` and over HTTP via `POST /api/voice/stop`.

### Verified measurements on the development PC

- `stop_speaking()` returned in ~15.9 ms during active playback; worker threads
  finished ~0.03 s later; queued utterances never played; `_speak_lock` and
  `_active_waveout` were released cleanly.
- With speakers stalled/unplugged, a 0.5 s clip completed/broke out in ~8.9 s
  total (including ~2.4–2.8 s spent inside `waveOutOpen` itself — a driver
  latency on this machine, not Python code).

## 8. Browser microphone and Windows audio clock stalls

### The frozen `AudioContext` discovery

Browser mic capture originally used Web Audio `AudioContext` → `ScriptProcessorNode`
for PCM → resample to 16 kHz WAV → `POST /api/voice/transcribe`. During testing on
this PC, `AudioContext.currentTime` never advanced and `onaudioprocess` never
fired — because Web Audio's rendering clock is tied to the default audio output
(sink) device, and this PC's Realtek render endpoints were in non-active
`DEVICE_STATE` (`4`/`8`, unplugged/disabled) with the default speaker muted at
volume `0.0`.

**Fix in `Code/static/app.js`:** create the capture `AudioContext` with a
**null output sink**:
1. `new AudioContext({ sinkId: { type: "none" } })` (where supported);
2. fall back to `new AudioContext()` and then `await ctx.setSinkId({ type: "none" })`
   inside `try/catch`.

With a null sink, `currentTime` advances and PCM callbacks run regardless of
whether speakers/headphones exist.

**Watchdog safety net:** even with the null sink, a 200 ms `graphTimer` checks
`totalSamples === 0` after **2.5 s** of recording and rejects with an error.
`runMicFlow` catches non-cancel errors from `captureViaBrowserMic` and
automatically falls back to the PC `waveIn` microphone (`captureViaPcMic`),
posting an explanatory note in chat. This watchdog is also why machines/browsers
without `setSinkId` support still cannot get stuck.

### Barge-in and half-duplex discipline

- Starting MIC (or `POST /api/voice/mic` with `{"recording": true}`) calls
  `Piper_stop_speaking()` immediately so Nova never gets recorded or talked over.
- While any mic is active (`stt.is_mic_active()` — server `_record_lock` or the
  browser's TTL-tracked `browser_mic_active`), `/api/voice/speak` returns
  `{"ok": true, "skipped": true, "reason": "mic active"}` unless `force: true`,
  and automatic blurts defer.
- Read-only Windows volume/mute inspection (`_audio_endpoint_levels()` in
  `stt.py`, using Core Audio COM `IMMDeviceEnumerator` → `IAudioEndpointVolume`)
  lets the UI warn via a `speaker-warning` badge/tooltip on the VOICE button
  when the default render endpoint is muted or at volume 0. Nova never changes
  system volume or mute settings programmatically.

### Whisper transcription accuracy changes (`stt.py`)

- Default language `"en"` (`NOVA_WHISPER_LANGUAGE`; `"auto"` or empty → `None`
  auto-detect) prevents short English phrases being misdetected as other
  languages.
- `NOVA_WHISPER_PROMPT` defaults to `""` (`None` passed as `initial_prompt`)
  because non-empty `initial_prompt` text is frequently hallucinated/echoed
  verbatim on near-silent audio.
- Silero `vad_filter=True` (with retry without VAD on exception),
  `condition_on_previous_text=False` (stops hallucination feedback loops),
  `no_speech_threshold=0.6`, `log_prob_threshold=-1.0`,
  `compression_ratio_threshold=2.4`, plus post-segment `no_speech_prob > 0.8 &&
  avg_logprob < -0.8` filtering and `_is_valid_transcript` rejecting credit
  phrases ("thanks for watching", etc.), punctuation-only strings, and 4+
  repeated single-word loops.
- Pure digital silence (`peak < 0.0004` after DC removal) returns `""` in
  `transcribe()` without running Whisper.

## 9. RAM-only camera captures and auto-delete of saved photos

- Browser **SNAPSHOT**, **RETAKE**, **PC SNAP** (`POST /api/camera/capture` with
  no `save` flag), chat attachments, and blurt webcam peeks all keep JPEG bytes
  in memory only (`Camera_capture_jpeg_bytes` / `Camera_capture_base64` → base64
  strings in `images`). They never call `cv2.imwrite` and never touch disk.
- `Camera_capture()` (and `POST /api/camera/save`) are the explicit "save a file"
  paths. They write `capture-YYYYMMDD-HHMMSS-mmm.jpg` in `Code/captures/` unless
  given a custom name.
- `_cleanup_captures()` deletes only `capture-*` `.jpg`/`.jpeg`/`.png` files older
  than `NOVA_CAPTURE_MAX_AGE` (default 3600 s) or beyond the newest
  `NOVA_CAPTURE_KEEP` (default 20). Custom-named files are explicitly excluded
  by the `startswith("capture-")` + extension check and are never deleted.
  `GET /captures/<file>` likewise only serves `capture-*` image files inside
  `Code/captures/` (no path traversal).
- Cleanup runs on `Camera_start`, saves, `Camera_cleanup()`, and periodically
  (at most once per 60 s) inside `Camera_status()`.

## 10. Spontaneous blurts

`Code/nova/blurt.py` + `Code/nova/modules/blurt.py`:

- Runs on a single daemon thread (`nova-blurt`) started by the enabled `blurt`
  module during `Modules_start()` and stopped during `Modules_stop()`.
- Default interval `NOVA_BLURT_INTERVAL=180` (3 minutes); `NOVA_BLURT_ENABLED=1`
  and `NOVA_BLURT_CAMERA=0` (text-only by default).
- Calls `ollama.stream_chat` directly (`think=False`, `stream=True`,
  `keep_alive=config.KEEP_ALIVE`, `options=config.MODEL_OPTIONS`), never calling
  `backend` chat — so chat history, mood, and `memories.json` are never modified.
- Defers automatic blurts during active chat streaming (`_chat_active > 0`),
  mic recording (`stt.is_mic_active()`), or within 15 s of chat activity;
  re-checks in 15 s.
- UI polls `GET /api/blurts?since=` every 5 s and queues blurts through the same
  serialized `speechChain` as chat replies when VOICE is on.

## 11. Memory caps and recall improvements

- `short_term` is capped at `MAX_SHORT_TERM_MEMORIES` (default 10,
  `NOVA_MAX_SHORT_TERM_MEMORIES`) and `general` at `MAX_GENERAL_MEMORIES`
  (default 20, `NOVA_MAX_GENERAL_MEMORIES`); `_trim_category` drops the oldest
  entries in that category (also applied when loading `memories.json`).
  Overall `MAX_MEMORIES = 200` still applies.
- `relevant_memories(query, limit=..., include_recent=...)` improves chat recall:
  - token stemming + synonym groups (e.g. related everyday terms map together);
  - `_fuzzy_close` Levenshtein-style similarity for small typos ("espreso" →
    "espresso");
  - `is_recall_query` (`_RECALL_QUERY_RE`) detects questions like "what do you
    remember about...?" / "do you remember...?" and searches all categories,
    filling spare slots with recent memories (full `limit`), while ordinary chat
    fills at most `min(3, limit)` recent general memories when keyword matches
    are sparse;
  - `_is_noise_memory` keeps bare greetings/reactions ("hi", "hello", "exactly")
    out of prompt injection even if old junk entries already exist in
    `memories.json` (existing file contents are left untouched on disk);
  - category tie-breaking priority and tighter `[REMEMBER: ...]` tag validation
    (rejects non-fact/question/command strings).
- `server.find_memories(query)` passes `include_recent=False` so explicit
  programmatic search returns strict matches only.

## 12. Files touched (cumulative)

- `.gitignore` — voice model patterns (and `Code/captures/`, `Code/recordings/`).
- `Code/nova/stt.py` — native `waveIn` capture, VAD, cancellation, device/mic
  status helpers, audio level read-out, normalization, Whisper decode filters.
- `Code/nova/tts.py` — speech text sanitization, `waveOut*` playback,
  `stop_speaking`/`Piper_stop_speaking` barge-in, bounded playback timeout.
- `Code/nova/camera.py` — RAM-only `Camera_capture_base64`/`_jpeg_bytes`,
  `capture-*` auto-clean policy and periodic sweep.
- `Code/nova/blurt.py` — spontaneous blurt background loop, deferral, in-memory
  queue, `Blurt_*` API.
- `Code/nova/modules/camera.py`, `Code/nova/modules/blurt.py` — enabled plug-in
  modules for camera and blurts.
- `Code/nova/html_server.py` — voice, mic status/config, camera (RAM default),
  and blurt HTTP routes.
- `Code/nova/backend.py` — camera payload helpers, blurt configure/list hooks,
  `note_chat_start`/`note_chat_end` around chat, `images` handling, recall header.
- `Code/server.py` — Arduino-style wrappers (`Whisper_*`, `Piper_stop_speaking`,
  `Camera_capture_base64`, `Camera_cleanup`, `Blurt_*`) and lowercase aliases.
- `Code/nova/config.py` — `qwen3.5:0.8b` decision model default plus `WHISPER_*`,
  `MIC_*`, `CAPTURE_*`, `BLURT_*`, and `MAX_*_MEMORIES` env settings.
- `Code/nova/memory.py` — category heuristics/validation, rolling caps, fuzzy
  and recall-query retrieval.
- `Code/nova/mood.py`, `Code/nova/ollama.py` — mood classifier, `think=False` on
  decision-model JSON calls.
- `Code/main.py` — terminal `--chat` voice loop resilience (`Whisper_listen`
  VAD, non-exiting on silence/errors, `Piper_stop_speaking` cleanup).
- `Code/static/index.html`, `Code/static/style.css`, `Code/static/app.js` —
  mic bar/meter/source dropdown/Cancel, speaker warning, RAM-only camera flow,
  BLURT button and polling, barge-in speech queue.
- `Code/examples/camera_example.py` — RAM-only default capture with `--save`
  and `--ask` flags.
- `README.md`, `DOCUMENTATION.md`, `RESEARCH_NOTES.md` — documentation.

## 13. Remaining follow-ups (hardware/environment dependent)

- **Microphone hardware on this PC:** `Microphone Array (AMD Audio Device)`
  captures only `-1/0/+1` dither (peak ~3e-5) via `waveIn` despite 82% unmuted
  volume and allowed privacy. Software handles it cleanly (raises actionable
  error, supports alternate device selection), but real acoustic mic tests on
  this PC need a working USB/built-in microphone or driver/noise-gate fix.
- **Speaker hardware on this PC:** Realtek speaker endpoints report non-active
  `DEVICE_STATE` (4 or 8) and the default speaker endpoint is muted at volume
  `0.0`. Connect/unmute speakers in Windows **Sound > Output** to hear Piper.
  Software side is safe (`waveOutReset` barge-in + `duration + 6s` bounded wait).
- **`waveOutOpen` driver latency:** opening a `waveOut` handle on this machine
  takes ~2.3–2.8 s before audio starts. Not blocking bugs in Nova (runs in a
  serialized worker and is bounded), but audible start delay when speakers do
  work. Keeping a persistent `HWAVEOUT` handle could reduce per-line start
  latency if desired later.
- `qwen3.5:0.8b` uses more RAM/disk than `qwen2.5:0.5b`; if the machine is tight
  on memory, set `NOVA_DECISION_MODEL` back to a smaller model (and keep
  `think=False`).
- Optional cleanup: remove the old model if no longer needed:
  `ollama rm qwen2.5:0.5b`.
