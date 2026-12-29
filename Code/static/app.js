// The outer `(() => { ... })();` is an immediately-invoked function expression:
// it keeps these variables private so they do not leak into the global scope.
(() => {
  "use strict";

  // Short helper: $("input") is the same as document.getElementById("input").
  const $ = (id) => document.getElementById(id);
  const messagesEl = $("messages");
  const inputEl = $("input");
  const sendBtn = $("sendBtn");
  const resetBtn = $("resetBtn");
  const statusDot = $("statusDot");
  const statusText = $("statusText");
  const modelChip = $("modelChip");
  const moodChip = $("moodChip");

  const voiceBtn = $("voiceBtn");
  const blurtBtn = $("blurtBtn");
  const micBtn = $("micBtn");
  const promptBtn = $("promptBtn");
  const promptModal = $("promptModal");
  const promptInput = $("promptInput");
  const promptSave = $("promptSave");
  const promptCancel = $("promptCancel");
  const promptClose = $("promptClose");
  const promptError = $("promptError");

  const memoryBtn = $("memoryBtn");
  const memoryModal = $("memoryModal");
  const memoryInput = $("memoryInput");
  const memoryCategory = $("memoryCategory");
  const memoryAdd = $("memoryAdd");
  const memoryFilters = $("memoryFilters");
  const memoryList = $("memoryList");
  const memoryClose = $("memoryClose");
  const memoryDone = $("memoryDone");
  const memoryError = $("memoryError");

  const camBtn = $("camBtn");
  const cameraModal = $("cameraModal");
  const cameraVideo = $("cameraVideo");
  const cameraStill = $("cameraStill");
  const cameraPlaceholder = $("cameraPlaceholder");
  const cameraError = $("cameraError");
  const cameraClose = $("cameraClose");
  const cameraSnap = $("cameraSnap");
  const cameraRetake = $("cameraRetake");
  const cameraPcSnap = $("cameraPcSnap");
  const attachmentWrap = $("attachmentWrap");
  const attachmentThumb = $("attachmentThumb");
  const attachmentRemove = $("attachmentRemove");

  const micBar = $("micBar");
  const micStatusText = $("micStatusText");
  const micMeterFill = $("micMeterFill");
  const micCancelBtn = $("micCancelBtn");
  const micSourceSelect = $("micSourceSelect");

  const MEMORY_CATEGORIES = [
    { key: "short_term", label: "SHORT-TERM" },
    { key: "personal", label: "PERSONAL" },
    { key: "preferences", label: "PREFERENCES" },
    { key: "routine", label: "ROUTINE" },
    { key: "projects", label: "PROJECTS" },
    { key: "work", label: "WORK" },
    { key: "education", label: "EDUCATION" },
    { key: "family", label: "FAMILY" },
    { key: "relationships", label: "RELATIONSHIPS" },
    { key: "pets", label: "PETS" },
    { key: "health", label: "HEALTH" },
    { key: "location", label: "LOCATION" },
    { key: "hobbies", label: "HOBBIES" },
    { key: "goals", label: "GOALS" },
    { key: "skills", label: "SKILLS" },
    { key: "technology", label: "TECHNOLOGY" },
    { key: "devices", label: "DEVICES" },
    { key: "possessions", label: "POSSESSIONS" },
    { key: "important_dates", label: "IMPORTANT DATES" },
    { key: "general", label: "GENERAL" },
  ];
  const CATEGORY_LABELS = Object.fromEntries(
    MEMORY_CATEGORIES.map((c) => [c.key, c.label])
  );

  let systemPrompt = "";
  let busy = false;
  let recording = false;
  let micPressed = false;
  let voiceEnabled = localStorage.getItem("nova.voice") !== "0";
  let memoryItems = [];
  let memoryFilter = "all";
  let moodPollTimer = null;
  let moodPollCount = 0;
  let cameraStream = null;
  let cameraShot = null;
  let pendingAttachment = null;
  let cameraBusy = false;
  let blurtEnabled = localStorage.getItem("nova.blurt") !== "0";
  let blurtLastId = null;
  let pendingBlurts = [];
  let speechChain = Promise.resolve();
  // Incremented whenever the user barges in (presses MIC / stops speech) so
  // any replies already queued for speaking are dropped instead of playing.
  let speechGeneration = 0;
  let micSession = null; // active mic capture handle { stop, cancel }
  let micSourcePref = localStorage.getItem("nova.micSource") || "auto";
  let pcMicDevices = [];
  let speakerMuted = false;

  // ---------- Rendering ----------
  // Convert <, >, &, quotes into safe HTML codes so user/model text cannot
  // inject HTML tags or scripts into the page (XSS protection).
  function escapeHtml(str) {
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatText(raw) {
    let html = escapeHtml(raw);
    html = html.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    html = html.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    return html;
  }

  function timeLabel() {
    return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  // Check whether the user is already near the bottom of the chat. If they
  // scrolled up to read old messages, we should not yank them back down.
  function nearBottom() {
    return messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight < 120;
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function showEmptyState() {
    messagesEl.innerHTML = "";
    const box = document.createElement("div");
    box.className = "empty-state";
    box.innerHTML =
      '<div class="glyph">// // //</div>' +
      '<p>CHANNEL OPEN. BEGIN THE SCENE.</p>' +
      '<p class="small">Ask Nova about a project, describe what you are working on, or just start talking.<br>' +
      'Edit the SYSTEM PROMPT to change Nova\'s base instructions.</p>';
    messagesEl.appendChild(box);
  }

  function addMessage(role, content, opts = {}) {
    if (messagesEl.querySelector(".empty-state")) messagesEl.innerHTML = "";

    const wrap = document.createElement("div");
    wrap.className = `msg ${role}${opts.error ? " error" : ""}`;

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const tagLabel = role === "user" ? "YOU" : opts.tag || "NOVA";
    meta.innerHTML =
      `<span class="tag">${escapeHtml(tagLabel)}</span>` +
      `<span class="time">${opts.time || timeLabel()}</span>`;

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";
    bubble.innerHTML = formatText(content);
    if (opts.imageUrl) {
      const img = document.createElement("img");
      img.className = "msg-image";
      img.src = opts.imageUrl;
      img.alt = "Camera photo";
      bubble.insertBefore(img, bubble.firstChild);
    }

    wrap.appendChild(meta);
    wrap.appendChild(bubble);
    messagesEl.appendChild(wrap);
    scrollToBottom();

    return {
      wrap,
      bubble,
      setContent(text, streaming = false) {
        bubble.innerHTML = formatText(text);
        bubble.classList.toggle("cursor-blink", streaming);
        if (nearBottom()) scrollToBottom();
      },
    };
  }

  // ---------- Status ----------
  function setBusy(value) {
    busy = value;
    sendBtn.disabled = value;
    micBtn.disabled = value;
    resetBtn.disabled = value;
    promptBtn.disabled = value;
    camBtn.disabled = value;
    statusDot.className = "dot" + (value ? " busy" : "");
    statusText.textContent = value
      ? "RECEIVING..."
      : recording
        ? "LISTENING..."
        : "ONLINE";
  }

  function mic_pressed() {
    // Returns true once after the MIC button was pressed, then resets.
    if (!micPressed) return false;
    micPressed = false;
    return true;
  }

  function updateVoiceButton() {
    voiceBtn.textContent = `VOICE: ${voiceEnabled ? "ON" : "OFF"}`;
    voiceBtn.classList.toggle("active", voiceEnabled);
    voiceBtn.classList.toggle("speaker-warning", speakerMuted);
    if (speakerMuted && voiceEnabled) {
      voiceBtn.title =
        "Windows speakers are muted or at 0 volume — Nova's voice will not be audible until you unmute them in Windows Sound settings";
    } else {
      voiceBtn.title = voiceEnabled
        ? "Nova's replies are spoken out loud"
        : "Click to speak Nova's replies out loud";
    }
  }

  function stopSpeakingLocal() {
    // Barge-in: drop queued speech locally and stop Piper on the PC speakers.
    speechGeneration += 1;
    pendingBlurts = [];
    fetch("/api/voice/stop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    }).catch(() => {});
  }

  function speakReply(text) {
    // Queue speech in order so a blurt never talks over a chat reply (or
    // another blurt). Skip anything queued before a MIC barge-in or VOICE OFF.
    const gen = speechGeneration;
    speechChain = speechChain
      .then(() => {
        if (gen !== speechGeneration || !voiceEnabled || recording) return null;
        return fetch("/api/voice/speak", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text }),
        });
      })
      .catch(() => {});
  }

  // ---------- Blurts (spontaneous remarks) ----------
  function updateBlurtButton() {
    blurtBtn.textContent = `BLURT: ${blurtEnabled ? "ON" : "OFF"}`;
    blurtBtn.classList.toggle("active", blurtEnabled);
    blurtBtn.title = blurtEnabled
      ? "Nova comments on what the webcam sees after 3 minutes with no mic/chat activity. Click to turn off; double-click to blurt now."
      : "Random blurts are off. Click to turn on; double-click to blurt once now.";
  }

  async function syncBlurtSettings(extra = {}) {
    try {
      const res = await fetch("/api/blurt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: blurtEnabled, ...extra }),
      });
      if (!res.ok) return;
      const data = await res.json();
      if (blurtLastId === null && typeof data.last_id === "number") {
        blurtLastId = data.last_id;
      }
    } catch (_) {
      // Server offline or restarting; polling will retry.
    }
  }

  function flushBlurts() {
    // Never interleave blurts with an active reply stream or mic recording.
    if (busy || recording) return;
    while (pendingBlurts.length) {
      const item = pendingBlurts.shift();
      addMessage("assistant", item.text, { tag: "NOVA · BLURT" });
      if (voiceEnabled) speakReply(item.text);
    }
  }

  async function pollBlurts() {
    try {
      if (blurtLastId === null) {
        // First poll: adopt the server's blurt setting (e.g. NOVA_BLURT_ENABLED)
        // and only show blurts made from now on, not old ones.
        const initRes = await fetch("/api/blurts?since=0", { cache: "no-store" });
        if (!initRes.ok) return;
        const initData = await initRes.json();
        blurtLastId = typeof initData.last_id === "number" ? initData.last_id : 0;
        if (typeof initData.enabled === "boolean") {
          blurtEnabled = initData.enabled;
          localStorage.setItem("nova.blurt", blurtEnabled ? "1" : "0");
          updateBlurtButton();
        }
        return;
      }
      const res = await fetch(`/api/blurts?since=${blurtLastId}`, {
        cache: "no-store",
      });
      if (!res.ok) return;
      const data = await res.json();
      if (typeof data.last_id === "number" && data.last_id > blurtLastId) {
        blurtLastId = data.last_id;
      }
      const items = (data.blurts || []).filter((item) => item && item.text);
      // Manual requests always show; automatic blurts only when enabled, and
      // keep just the newest one so old remarks never pile up while busy.
      const manualQueued = pendingBlurts.filter((i) => i.manual);
      const newManual = items
        .filter((i) => i.manual)
        .map((i) => ({ text: String(i.text), manual: true }));
      const autoItems = items.filter((i) => !i.manual);
      const nextAuto =
        blurtEnabled && autoItems.length
          ? [{ text: String(autoItems[autoItems.length - 1].text), manual: false }]
          : [];
      pendingBlurts = [...manualQueued, ...newManual, ...nextAuto].slice(-3);
      flushBlurts();
    } catch (_) {
      // Ignore transient network errors and retry on the next tick.
    }
  }

  // ---------- Microphone input ----------
  // Browser mic uses Web Audio PCM -> 16 kHz WAV (no MediaRecorder/ffmpeg
  // needed). When browser mic is unavailable (e.g. LAN over HTTP), we fall
  // back to the server's Windows waveIn recorder via /api/voice/listen.

  function reportBrowserMic(active) {
    fetch("/api/voice/mic", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ recording: active }),
      keepalive: true,
    }).catch(() => {});
  }

  function setMicUi(state, message, indeterminate) {
    micBar.classList.toggle("hidden", state === "idle");
    micBar.classList.toggle("processing", state === "processing");
    micBar.classList.toggle("indeterminate", !!indeterminate);
    micBtn.classList.toggle("listening", state === "listening");
    micBtn.disabled = state === "processing" || (state === "idle" && busy);
    micBtn.textContent = state === "listening" ? "STOP" : state === "processing" ? "..." : "MIC";
    micBtn.title =
      state === "listening"
        ? "Listening... click STOP to send now, pause speaking to auto-send"
        : state === "processing"
          ? "Transcribing your voice..."
          : "Talk to Nova: click MIC, speak, then click STOP or pause to send";
    if (message) micStatusText.textContent = message;
    if (state !== "listening") micMeterFill.style.width = "0%";
    if (state === "listening") {
      statusDot.className = "dot busy";
      statusText.textContent = "LISTENING...";
    } else if (!busy) {
      statusDot.className = "dot";
      statusText.textContent = "ONLINE";
    }
  }

  function resampleLinear(input, fromRate, toRate) {
    if (fromRate === toRate || !input.length) return input;
    // Gentle one-pole low-pass (~7 kHz) before downsampling to reduce aliasing.
    let filtered = input;
    if (fromRate > toRate) {
      filtered = new Float32Array(input.length);
      const alpha = 1 - Math.exp((-2 * Math.PI * 7000) / fromRate);
      let prev = 0;
      for (let i = 0; i < input.length; i++) {
        prev = prev + alpha * (input[i] - prev);
        filtered[i] = prev;
      }
    }
    const outLength = Math.max(1, Math.round((filtered.length * toRate) / fromRate));
    const out = new Float32Array(outLength);
    const ratio = fromRate / toRate;
    for (let i = 0; i < outLength; i++) {
      const pos = i * ratio;
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const a = filtered[idx] || 0;
      const b = idx + 1 < filtered.length ? filtered[idx + 1] : a;
      out[i] = a + (b - a) * frac;
    }
    return out;
  }

  function encodeWav16k(samples) {
    const numSamples = samples.length;
    const buffer = new ArrayBuffer(44 + numSamples * 2);
    const view = new DataView(buffer);
    const writeStr = (off, s) => {
      for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + numSamples * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true); // PCM chunk size
    view.setUint16(20, 1, true); // format = PCM
    view.setUint16(22, 1, true); // mono
    view.setUint32(24, 16000, true); // sample rate
    view.setUint32(28, 32000, true); // byte rate
    view.setUint16(32, 2, true); // block align
    view.setUint16(34, 16, true); // bits per sample
    writeStr(36, "data");
    view.setUint32(40, numSamples * 2, true);
    let off = 44;
    for (let i = 0; i < numSamples; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(off, Math.round(s < 0 ? s * 32768 : s * 32767), true);
      off += 2;
    }
    return new Uint8Array(buffer);
  }

  function bytesToBase64(bytes) {
    let binary = "";
    const chunkSize = 0x8000;
    for (let i = 0; i < bytes.length; i += chunkSize) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize));
    }
    return btoa(binary);
  }

  function makeMicCancelError() {
    const err = new Error("Microphone recording cancelled.");
    err.micCancelled = true;
    return err;
  }

  async function transcribePcm(pcm, sampleRate) {
    const pcm16k = resampleLinear(pcm, sampleRate, 16000);
    const wavBytes = encodeWav16k(pcm16k);
    const res = await fetch("/api/voice/transcribe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ audio: bytesToBase64(wavBytes) }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `Transcription failed (HTTP ${res.status})`);
    }
    return (data.text || "").trim();
  }

  async function captureViaBrowserMic() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !AudioCtx) {
      throw new Error("Browser mic needs localhost or HTTPS (getUserMedia unavailable).");
    }

    setMicUi("listening", "CONNECTING TO MICROPHONE...", true);
    let stopSession = null;
    let rejectCancel = null;
    const cancelPromise = new Promise((_, rej) => {
      rejectCancel = rej;
    });
    // Swallow unhandled rejection if getUserMedia settles first.
    cancelPromise.catch(() => {});

    const session = {
      stop: () => {
        if (stopSession) stopSession("manual");
        else rejectCancel(makeMicCancelError());
      },
      cancel: () => {
        rejectCancel(makeMicCancelError());
        if (stopSession) stopSession("cancel");
      },
    };
    micSession = session;

    let stream = null;
    let permTimer = null;
    let ctx = null;
    let processor = null;
    let source = null;
    let silentGain = null;
    let reportTimer = null;
    let vadTimer = null;
    let graphTimer = null;
    let cleanedUp = false;

    const cleanupAudio = () => {
      if (cleanedUp) return;
      cleanedUp = true;
      if (reportTimer) clearInterval(reportTimer);
      if (vadTimer) clearInterval(vadTimer);
      if (graphTimer) clearInterval(graphTimer);
      if (processor) {
        processor.onaudioprocess = null;
        try { processor.disconnect(); } catch (_) {}
      }
      try { if (source) source.disconnect(); } catch (_) {}
      try { if (silentGain) silentGain.disconnect(); } catch (_) {}
      if (stream) stream.getTracks().forEach((t) => { try { t.stop(); } catch (_) {} });
      if (ctx) { try { ctx.close().catch(() => {}); } catch (_) {} }
      reportBrowserMic(false);
    };

    try {
      permTimer = setTimeout(() => {
        rejectCancel(new Error("Microphone permission timed out (10s). Allow access or choose MIC: PC DEFAULT."));
      }, 10000);

      stream = await Promise.race([
        navigator.mediaDevices.getUserMedia({
          audio: {
            channelCount: { ideal: 1 },
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
          video: false,
        }),
        cancelPromise,
      ]);
      clearTimeout(permTimer);
      permTimer = null;

      if (micSession !== session || session.cancelled) {
        throw makeMicCancelError();
      }

      // Run the capture graph on a "none" (no-output) sink when supported.
      // With the default speaker sink, Web Audio freezes (currentTime never
      // advances, onaudioprocess never fires) whenever Windows' default output
      // device is unplugged, a stalled HDMI monitor, or a sleeping headset.
      // We never play sound through this context anyway (silentGain is 0).
      ctx = null;
      try {
        ctx = new AudioCtx({ sinkId: { type: "none" } });
      } catch (_) {
        ctx = null;
      }
      if (!ctx) ctx = new AudioCtx();
      if (ctx.state === "suspended") {
        try { await ctx.resume(); } catch (_) {}
      }
      if (ctx.setSinkId) {
        try { await ctx.setSinkId({ type: "none" }); } catch (_) {}
      }
      const sampleRate = ctx.sampleRate || 48000;
      source = ctx.createMediaStreamSource(stream);
      processor = ctx.createScriptProcessor(2048, 1, 1);
      silentGain = ctx.createGain();
      silentGain.gain.value = 0; // keep graph running without audible feedback
      source.connect(processor);
      processor.connect(silentGain);
      silentGain.connect(ctx.destination);

      reportBrowserMic(true);

      const pcm = await new Promise((resolve, rejectPcm) => {
        const chunks = [];
        let totalSamples = 0;
        let noiseFloor = 0.004;
        let speechStarted = false;
        const startTime = performance.now();
        let lastSpeechAt = startTime;
        let finished = false;

        const finish = (reason) => {
          if (finished) return;
          finished = true;
          cleanupAudio();
          if (reason === "cancel") {
            resolve({ cancelled: true });
            return;
          }
          if (reason === "no-speech" || totalSamples < sampleRate * 0.3) {
            resolve({ noSpeech: true });
            return;
          }
          const merged = new Float32Array(totalSamples);
          let offset = 0;
          for (const c of chunks) {
            merged.set(c, offset);
            offset += c.length;
          }
          resolve({ pcm: merged, sampleRate });
        };

        stopSession = (mode) => finish(mode === "cancel" ? "cancel" : "manual");

        const checkAutoStop = () => {
          if (finished) return;
          const now = performance.now();
          if (!speechStarted && now - startTime >= 8000) {
            finish("no-speech");
            return;
          }
          if (speechStarted && now - lastSpeechAt >= 1400) {
            finish("silence");
            return;
          }
          if (now - startTime >= 20000) finish("max");
        };

        processor.onaudioprocess = (event) => {
          if (finished) return;
          const input = new Float32Array(event.inputBuffer.getChannelData(0));
          chunks.push(input);
          totalSamples += input.length;

          let sumSq = 0;
          for (let i = 0; i < input.length; i++) sumSq += input[i] * input[i];
          const rms = Math.sqrt(sumSq / input.length);

          const level = Math.min(100, Math.round(Math.pow(Math.min(1, rms * 9), 0.7) * 100));
          micMeterFill.style.width = level + "%";

          if (rms < noiseFloor * 2.5) noiseFloor = noiseFloor * 0.95 + rms * 0.05;
          const threshold = Math.max(0.015, noiseFloor * 3.5);
          if (rms >= threshold) {
            if (!speechStarted) {
              speechStarted = true;
              micStatusText.textContent = "HEARING YOU — pause or click STOP to send";
            }
            lastSpeechAt = performance.now();
          }
          checkAutoStop();
        };

        reportTimer = setInterval(() => reportBrowserMic(true), 15000);
        vadTimer = setInterval(checkAutoStop, 100);
        // If no audio callbacks arrive within 2.5s, the browser audio engine
        // is stalled. Reject fast so runMicFlow falls back to the PC mic
        // instead of silently timing out with "no speech" after 8s.
        graphTimer = setInterval(() => {
          if (finished) return;
          if (totalSamples === 0 && performance.now() - startTime >= 2500) {
            finished = true;
            rejectPcm(
              new Error("Browser audio graph produced no samples (audio clock stalled).")
            );
          }
        }, 200);
      });

      if (pcm.cancelled) return { text: "", reason: "cancel" };
      if (pcm.noSpeech) return { text: "", reason: "no-speech" };

      setMicUi("processing", "TRANSCRIBING...", false);
      const text = await transcribePcm(pcm.pcm, pcm.sampleRate);
      return { text, reason: text ? "ok" : "empty" };
    } catch (err) {
      cleanupAudio();
      throw err;
    } finally {
      if (permTimer) clearTimeout(permTimer);
      cleanupAudio();
    }
  }

  async function captureViaPcMic(deviceIdx) {
    setMicUi("listening", "PC MIC LISTENING — speak now (stops on pause)", true);
    let stopRequested = false;
    const cancelOnServer = () => {
      stopRequested = true;
      fetch("/api/voice/mic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cancel: true }),
      }).catch(() => {});
    };
    micSession = { stop: cancelOnServer, cancel: cancelOnServer };

    const body = {
      seconds: 20,
      vad: true,
      max_seconds: 20,
      silence_seconds: 1.2,
      start_timeout: 8,
    };
    if (deviceIdx !== null && Number.isInteger(deviceIdx)) body.device = deviceIdx;

    const res = await fetch("/api/voice/listen", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (data.cancelled || stopRequested) return { text: "", reason: "cancel" };
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    const text = (data.text || "").trim();
    return { text, reason: text ? "ok" : "empty" };
  }

  async function runMicFlow(wantPc, deviceIdx) {
    let heard = "";
    try {
      let outcome;
      if (wantPc) {
        outcome = await captureViaPcMic(deviceIdx);
      } else {
        try {
          outcome = await captureViaBrowserMic();
        } catch (err) {
          if (err && err.micCancelled) throw err;
          // Browser mic blocked/unavailable: automatically try PC microphone.
          outcome = await captureViaPcMic(null).catch((pcErr) => {
            throw new Error(
              `Browser mic: ${err.message} | PC mic: ${String(pcErr.message || pcErr).replace(/^Voice input failed:\s*/i, "")}`
            );
          });
          addMessage("assistant", "Using the PC microphone for this recording.", {});
        }
      }
      if (outcome.reason === "ok" && outcome.text) {
        heard = outcome.text;
      } else if (outcome.reason === "no-speech") {
        addMessage(
          "assistant",
          "No speech detected (8s limit). Click MIC and speak once the mic light turns on.",
          { error: true }
        );
      } else if (outcome.reason === "empty") {
        addMessage("assistant", "Didn't catch that — try speaking a little louder or closer.", {
          error: true,
        });
      }
    } catch (err) {
      if (!err || !err.micCancelled) {
        addMessage("assistant", `Voice input failed: ${err.message || err}`, { error: true });
      }
    } finally {
      recording = false;
      micSession = null;
      reportBrowserMic(false);
      setMicUi("idle");
      if (!heard) flushBlurts();
    }

    if (heard) {
      inputEl.value = heard;
      autoResize();
      await sendMessage();
    }
  }

  function listenMessage() {
    if (recording) {
      // Second click on MIC acts as STOP: finish recording and transcribe now.
      if (micSession && micSession.stop) micSession.stop();
      return;
    }
    if (busy) return;
    recording = true;
    micPressed = true;
    // Barge in on Nova's voice (queued speech + currently playing Piper).
    stopSpeakingLocal();

    const canBrowserMic = !!(
      navigator.mediaDevices &&
      navigator.mediaDevices.getUserMedia &&
      window.isSecureContext !== false
    );
    const pref = micSourcePref || "auto";
    const wantPc = pref === "pc" || pref.indexOf("pc:") === 0 || !canBrowserMic;
    const deviceIdx = pref.indexOf("pc:") === 0 ? Number(pref.slice(3)) : null;
    runMicFlow(wantPc, Number.isInteger(deviceIdx) ? deviceIdx : null);
  }

  function cancelActiveMic() {
    if (recording && micSession && micSession.cancel) micSession.cancel();
  }

  function populateMicSources() {
    const current = micSourcePref;
    micSourceSelect.innerHTML =
      '<option value="auto">MIC: AUTO</option>' +
      '<option value="browser">MIC: BROWSER</option>' +
      '<option value="pc">MIC: PC DEFAULT</option>';
    for (const d of pcMicDevices) {
      const opt = document.createElement("option");
      opt.value = `pc:${d.index}`;
      const label = `PC: ${d.name}`;
      opt.textContent = label.length > 28 ? label.slice(0, 27) + "…" : label;
      opt.title = d.name;
      micSourceSelect.appendChild(opt);
    }
    const values = Array.from(micSourceSelect.options).map((o) => o.value);
    micSourceSelect.value = values.includes(current) ? current : "auto";
  }

  async function initMicStatus() {
    try {
      // Clear any stale browser-mic flag left behind by a page reload.
      const res = await fetch("/api/voice/mic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ recording: false }),
      });
      if (!res.ok) return;
      const data = await res.json();
      pcMicDevices = Array.isArray(data.devices) ? data.devices : [];
      populateMicSources();
      const render = data.audio && data.audio.render;
      if (render && (render.muted || render.volume === 0)) {
        speakerMuted = true;
        updateVoiceButton();
      }
    } catch (_) {
      // Voice status is best-effort; recording still works without it.
    }
  }

  function setOffline() {
    statusDot.className = "dot offline";
    statusText.textContent = "OFFLINE";
  }

  // ---------- Mood ----------
  function fallbackMoodLabel(value) {
    if (value <= -4) return "furious";
    if (value <= -2) return "angry";
    if (value === -1) return "annoyed";
    if (value === 0) return "neutral";
    if (value <= 2) return "pleased";
    if (value <= 4) return "happy";
    return "delighted";
  }

  function updateMood(value, label) {
    let mood = Number(value);
    if (!Number.isFinite(mood)) mood = 0;
    mood = Math.max(-5, Math.min(5, Math.round(mood)));
    const sign = mood > 0 ? "+" : "";
    const textLabel = (label || fallbackMoodLabel(mood)).toUpperCase();
    moodChip.textContent = `MOOD: ${sign}${mood} ${textLabel}`;
    moodChip.classList.remove("mood-pos", "mood-neg", "mood-zero");
    moodChip.classList.add(mood > 0 ? "mood-pos" : mood < 0 ? "mood-neg" : "mood-zero");
    moodChip.title = `Nova's mood: ${sign}${mood} (-5 mad to +5 happy)`;
  }

  // `async` means this function returns a Promise. `await` pauses this function
  // until the network request finishes, without freezing the rest of the page.
  async function refreshMood() {
    try {
      const res = await fetch("/api/mood", { cache: "no-store" });
      // res.ok is false for errors like 404 or 500.
      if (!res.ok) return null;
      const data = await res.json();
      updateMood(data.mood, data.label);
      return data;
    } catch (_) {
      // Network failure (server stopped, etc.); the UI simply keeps its old mood.
      return null;
    }
  }

  function stopMoodPolling() {
    if (moodPollTimer !== null) {
      clearTimeout(moodPollTimer);
      moodPollTimer = null;
    }
  }

  // Memory classification runs in a background thread on the server, so the
  // page checks back every ~1.2 seconds while `pending` is above zero.
  // The count limit prevents polling forever if something gets stuck.
  async function pollMoodUntilDone() {
    moodPollTimer = null;
    const data = await refreshMood();
    // If the memories window is open, refresh its list too.
    if (!memoryModal.classList.contains("hidden")) loadMemories();
    // Older servers did not send `pending`; keep a short fallback poll.
    const serverOld = data && typeof data.pending !== "number";
    if (data && data.pending > 0 && moodPollCount < 80) {
      moodPollCount++;
      moodPollTimer = setTimeout(pollMoodUntilDone, 1200);
    } else if (serverOld && moodPollCount < 6) {
      moodPollCount++;
      moodPollTimer = setTimeout(pollMoodUntilDone, 1500);
    } else {
      moodPollCount = 0;
    }
  }

  function scheduleMoodRefresh() {
    stopMoodPolling();
    moodPollCount = 0;
    // Wait 600 ms before the first poll so the server can start its background job.
    moodPollTimer = setTimeout(pollMoodUntilDone, 600);
  }

  // ---------- API ----------
  async function loadState() {
    try {
      const res = await fetch("/api/state", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      systemPrompt = data.system_prompt || "";
      modelChip.textContent = `MODEL: ${(data.model || "unknown").toUpperCase()}`;
      updateMood(data.mood, data.mood_label);
      if (data.pending_updates > 0) scheduleMoodRefresh();

      messagesEl.innerHTML = "";
      if (data.history && data.history.length) {
        for (const msg of data.history) addMessage(msg.role, msg.content);
      } else {
        showEmptyState();
      }
    } catch (err) {
      setOffline();
      showEmptyState();
      addMessage("assistant", `Could not connect to the NOVA server: ${err.message}`, {
        error: true,
      });
    }
  }

  async function sendMessage() {
    const rawText = inputEl.value.trim();
    const attachment = pendingAttachment;
    if ((!rawText && !attachment) || busy) return;

    const text = rawText || "What do you see in this photo?";
    inputEl.value = "";
    clearAttachment();
    autoResize();
    addMessage("user", text, attachment ? { imageUrl: attachment.dataUrl } : {});

    const reply = addMessage("assistant", "", { time: "--:--" });
    reply.bubble.classList.add("cursor-blink");
    messagesEl.lastElementChild.querySelector(".time").textContent = timeLabel();

    setBusy(true);
    let full = "";
    let failed = false;

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          attachment
            ? { message: text, images: [attachment.base64] }
            : { message: text }
        ),
      });

      if (!res.ok || !res.body) {
        let detail = `HTTP ${res.status}`;
        try {
          const err = await res.json();
          if (err.error) detail = err.error;
        } catch (_) {}
        throw new Error(detail);
      }

      // Streaming response: read the body in small pieces instead of waiting
      // for the whole reply. Each network chunk may contain zero, one, or many
      // complete NDJSON lines, so `buffer` holds unfinished text between reads.
      const reader = res.body.getReader();
      const decoder = new TextDecoder(); // turns raw bytes into text
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        // stream: true handles multi-byte characters split across chunks.
        buffer += decoder.decode(value, { stream: true });

        // Pull out every complete line (each line is one JSON object).
        let newline;
        while ((newline = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, newline).trim();
          buffer = buffer.slice(newline + 1); // keep the unfinished remainder
          if (!line) continue;

          let event;
          try {
            event = JSON.parse(line);
          } catch (_) {
            // Ignore a malformed line instead of breaking the whole chat.
            continue;
          }

          if (event.error) {
            failed = true;
            reply.wrap.classList.add("error");
            reply.setContent(event.error);
          } else if (event.delta) {
            full += event.delta;
            reply.setContent(full, true);
          }
        }
      }

      if (!full && !failed) {
        failed = true;
        reply.wrap.classList.add("error");
        reply.setContent("[empty response from model]");
      } else if (!failed) {
        reply.setContent(full, false);
      }
    } catch (err) {
      failed = true;
      reply.wrap.classList.add("error");
      reply.setContent(`Connection error: ${err.message}`);
    } finally {
      // `finally` always runs, whether the request succeeded or failed, so the
      // input box never stays locked.
      reply.bubble.classList.remove("cursor-blink");
      setBusy(false);
      if (!failed) {
        if (voiceEnabled && full.trim()) speakReply(full);
        refreshMood();
        scheduleMoodRefresh();
      }
      flushBlurts();
      inputEl.focus();
    }
  }

  async function resetSession() {
    if (busy) return;
    stopSpeakingLocal();
    setBusy(true);
    try {
      await fetch("/api/reset", { method: "POST" });
      showEmptyState();
      setBusy(false);
      inputEl.focus();
    } catch (err) {
      setBusy(false);
      addMessage("assistant", `Could not reset session: ${err.message}`, { error: true });
    }
  }

  // ---------- Prompt modal ----------
  function openPromptModal() {
    promptInput.value = systemPrompt;
    promptError.classList.add("hidden");
    promptModal.classList.remove("hidden");
    promptInput.focus();
  }

  function closePromptModal() {
    promptModal.classList.add("hidden");
  }

  async function savePrompt() {
    const value = promptInput.value.trim();
    if (!value) {
      promptError.textContent = "Prompt cannot be empty.";
      promptError.classList.remove("hidden");
      return;
    }
    promptSave.disabled = true;
    try {
      const res = await fetch("/api/prompt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ system_prompt: value }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      systemPrompt = value;
      showEmptyState();
      closePromptModal();
    } catch (err) {
      promptError.textContent = `Could not save prompt: ${err.message}`;
      promptError.classList.remove("hidden");
    } finally {
      promptSave.disabled = false;
    }
  }

  // ---------- Memories modal ----------
  function categoryLabel(category) {
    return CATEGORY_LABELS[category] || CATEGORY_LABELS.general;
  }

  function renderMemoryFilters(memories) {
    memoryFilters.innerHTML = "";
    const filters = [{ key: "all", label: "ALL" }, ...MEMORY_CATEGORIES];
    for (const filter of filters) {
      const count =
        filter.key === "all"
          ? memories.length
          : memories.filter((m) => (m.category || "general") === filter.key).length;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "memory-filter" + (memoryFilter === filter.key ? " active" : "");
      btn.textContent = `${filter.label} (${count})`;
      btn.addEventListener("click", () => {
        memoryFilter = filter.key;
        renderMemories(memoryItems);
      });
      memoryFilters.appendChild(btn);
    }
  }

  function renderMemories(memories) {
    memoryItems = memories || [];
    renderMemoryFilters(memoryItems);
    memoryList.innerHTML = "";
    const visible =
      memoryFilter === "all"
        ? memoryItems
        : memoryItems.filter((m) => (m.category || "general") === memoryFilter);
    if (!visible.length) {
      const empty = document.createElement("p");
      empty.className = "memory-empty";
      empty.textContent = memoryItems.length
        ? "No memories in this category."
        : "No memories saved yet.";
      memoryList.appendChild(empty);
      return;
    }
    for (const mem of visible) {
      const item = document.createElement("div");
      item.className = "memory-item";

      const content = document.createElement("div");
      content.className = "memory-content";

      const category = mem.category || "general";
      const tag = document.createElement("span");
      tag.className = `memory-cat cat-${category}`;
      tag.textContent = categoryLabel(category);

      const text = document.createElement("span");
      text.className = "memory-text";
      text.textContent = mem.text;

      content.appendChild(tag);
      content.appendChild(text);

      const del = document.createElement("button");
      del.className = "icon-btn";
      del.type = "button";
      del.title = "Delete memory";
      del.setAttribute("aria-label", "Delete memory");
      del.innerHTML = "&times;";
      del.addEventListener("click", () => deleteMemory(mem.text));

      item.appendChild(content);
      item.appendChild(del);
      memoryList.appendChild(item);
    }
  }

  async function loadMemories() {
    try {
      const res = await fetch("/api/memories", { cache: "no-store" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      memoryError.classList.add("hidden");
      renderMemories(data.memories);
    } catch (err) {
      memoryError.textContent = `Could not load memories: ${err.message}`;
      memoryError.classList.remove("hidden");
    }
  }

  function openMemoryModal() {
    memoryInput.value = "";
    memoryCategory.value = "";
    memoryFilter = "all";
    memoryError.classList.add("hidden");
    memoryModal.classList.remove("hidden");
    loadMemories();
    memoryInput.focus();
  }

  function closeMemoryModal() {
    memoryModal.classList.add("hidden");
  }

  async function addMemory() {
    const text = memoryInput.value.trim();
    if (!text) {
      memoryError.textContent = "Memory cannot be empty.";
      memoryError.classList.remove("hidden");
      return;
    }
    memoryAdd.disabled = true;
    try {
      const category = memoryCategory.value;
      const res = await fetch("/api/memories", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, category }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      memoryInput.value = "";
      memoryCategory.value = "";
      memoryError.classList.add("hidden");
      renderMemories(data.memories);
    } catch (err) {
      memoryError.textContent = `Could not save memory: ${err.message}`;
      memoryError.classList.remove("hidden");
    } finally {
      memoryAdd.disabled = false;
    }
  }

  async function deleteMemory(text) {
    memoryError.classList.add("hidden");
    try {
      const res = await fetch("/api/memories/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      renderMemories(data.memories);
    } catch (err) {
      memoryError.textContent = `Could not delete memory: ${err.message}`;
      memoryError.classList.remove("hidden");
    }
  }

  // ---------- Camera ----------
  function stopCameraStream() {
    if (cameraStream) {
      for (const track of cameraStream.getTracks()) track.stop();
      cameraStream = null;
    }
    cameraVideo.srcObject = null;
  }

  function showCameraError(message) {
    if (message) {
      cameraError.textContent = message;
      cameraError.classList.remove("hidden");
    } else {
      cameraError.textContent = "";
      cameraError.classList.add("hidden");
    }
  }

  function resetCameraPreview() {
    cameraShot = null;
    cameraStill.classList.add("hidden");
    cameraStill.removeAttribute("src");
    cameraVideo.classList.remove("hidden");
    cameraSnap.textContent = "SNAPSHOT";
    cameraRetake.disabled = true;
  }

  function showCameraShot(shot) {
    cameraShot = shot;
    stopCameraStream();
    cameraVideo.classList.add("hidden");
    cameraPlaceholder.classList.add("hidden");
    cameraStill.src = shot.dataUrl;
    cameraStill.classList.remove("hidden");
    cameraSnap.textContent = "USE PHOTO";
    cameraRetake.disabled = false;
  }

  function clearAttachment() {
    pendingAttachment = null;
    attachmentWrap.classList.add("hidden");
    attachmentThumb.removeAttribute("src");
  }

  async function startCameraStream() {
    resetCameraPreview();
    showCameraError("");
    stopCameraStream();
    cameraPlaceholder.textContent = "Starting camera...";
    cameraPlaceholder.classList.remove("hidden");

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      cameraPlaceholder.textContent =
        "Browser preview needs localhost/HTTPS. Click PC SNAP or SNAPSHOT.";
      return;
    }
    try {
      cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      // User might have closed the modal while permission dialog was open.
      if (cameraModal.classList.contains("hidden")) {
        stopCameraStream();
        return;
      }
      cameraVideo.srcObject = cameraStream;
      await cameraVideo.play().catch(() => {});
      cameraPlaceholder.classList.add("hidden");
    } catch (err) {
      stopCameraStream();
      cameraPlaceholder.textContent = "Browser camera unavailable - use PC SNAP.";
      showCameraError(
        `Browser camera could not start (${err.message}). ` +
          "Click SNAPSHOT or PC SNAP to capture using the PC webcam."
      );
    }
  }

  function openCameraModal() {
    if (busy) return;
    cameraError.textContent = "";
    cameraModal.classList.remove("hidden");
    startCameraStream();
  }

  function closeCameraModal() {
    stopCameraStream();
    cameraModal.classList.add("hidden");
  }

  function dataUrlBase64(dataUrl) {
    const idx = dataUrl.indexOf(",");
    return idx >= 0 ? dataUrl.slice(idx + 1) : dataUrl;
  }

  function captureFromVideo() {
    if (!cameraStream || cameraVideo.readyState < 2 || !cameraVideo.videoWidth) {
      throw new Error("Browser camera stream is not ready.");
    }
    const canvas = document.createElement("canvas");
    canvas.width = cameraVideo.videoWidth;
    canvas.height = cameraVideo.videoHeight;
    canvas.getContext("2d").drawImage(cameraVideo, 0, 0, canvas.width, canvas.height);
    const dataUrl = canvas.toDataURL("image/jpeg", 0.85);
    return { dataUrl, base64: dataUrlBase64(dataUrl) };
  }

  async function captureFromPcWebcam() {
    if (cameraBusy) return;
    cameraBusy = true;
    cameraSnap.disabled = true;
    cameraPcSnap.disabled = true;
    cameraRetake.disabled = true;
    showCameraError("");
    cameraPlaceholder.textContent = "Capturing from PC webcam...";
    if (!cameraShot) {
      cameraVideo.classList.add("hidden");
      cameraPlaceholder.classList.remove("hidden");
    }
    try {
      // Captures in RAM only (no photo file is written to disk).
      const res = await fetch("/api/camera/capture", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);

      const dataUrl =
        data.data_url ||
        `data:image/jpeg;base64,${data.image || ""}`;
      if (!data.data_url && !data.image) {
        throw new Error("Camera did not return an image.");
      }
      showCameraShot({ dataUrl, base64: dataUrlBase64(dataUrl) });
    } catch (err) {
      showCameraError(err.message);
      if (!cameraShot) {
        cameraPlaceholder.textContent = "Capture failed.";
        cameraPlaceholder.classList.remove("hidden");
      }
    } finally {
      cameraBusy = false;
      cameraSnap.disabled = false;
      cameraPcSnap.disabled = false;
      cameraSnap.textContent = cameraShot ? "USE PHOTO" : "SNAPSHOT";
      cameraRetake.disabled = !cameraShot;
    }
  }

  async function handleCameraSnap() {
    if (cameraBusy) return;
    if (cameraShot) {
      pendingAttachment = cameraShot;
      attachmentThumb.src = cameraShot.dataUrl;
      attachmentWrap.classList.remove("hidden");
      closeCameraModal();
      inputEl.focus();
      return;
    }
    if (cameraStream && cameraVideo.readyState >= 2) {
      try {
        // Browser canvas snapshot stays in page memory; nothing saved to disk.
        const shot = captureFromVideo();
        showCameraShot(shot);
        return;
      } catch (err) {
        showCameraError(err.message);
      }
    }
    // Fallback when browser camera isn't available (for example LAN over HTTP).
    await captureFromPcWebcam();
  }

  // ---------- Input ----------
  function autoResize() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 150) + "px";
  }

  inputEl.addEventListener("input", autoResize);
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  sendBtn.addEventListener("click", sendMessage);
  micBtn.addEventListener("click", listenMessage);
  micCancelBtn.addEventListener("click", cancelActiveMic);
  micSourceSelect.addEventListener("change", () => {
    micSourcePref = micSourceSelect.value;
    localStorage.setItem("nova.micSource", micSourcePref);
    if (micSourcePref === "pc" || micSourcePref.indexOf("pc:") === 0) {
      const idx = micSourcePref.indexOf("pc:") === 0 ? Number(micSourcePref.slice(3)) : null;
      fetch("/api/voice/mic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device: Number.isInteger(idx) ? idx : null }),
      }).catch(() => {});
    }
  });
  voiceBtn.addEventListener("click", () => {
    voiceEnabled = !voiceEnabled;
    localStorage.setItem("nova.voice", voiceEnabled ? "1" : "0");
    updateVoiceButton();
    if (!voiceEnabled) stopSpeakingLocal();
  });
  blurtBtn.addEventListener("click", () => {
    blurtEnabled = !blurtEnabled;
    localStorage.setItem("nova.blurt", blurtEnabled ? "1" : "0");
    updateBlurtButton();
    syncBlurtSettings();
  });
  blurtBtn.addEventListener("dblclick", () => {
    syncBlurtSettings({ trigger: true });
  });
  resetBtn.addEventListener("click", resetSession);

  promptBtn.addEventListener("click", openPromptModal);
  promptCancel.addEventListener("click", closePromptModal);
  promptClose.addEventListener("click", closePromptModal);
  promptSave.addEventListener("click", savePrompt);
  promptModal.addEventListener("click", (e) => {
    if (e.target === promptModal) closePromptModal();
  });

  memoryBtn.addEventListener("click", openMemoryModal);
  memoryClose.addEventListener("click", closeMemoryModal);
  memoryDone.addEventListener("click", closeMemoryModal);
  memoryAdd.addEventListener("click", addMemory);
  memoryInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      addMemory();
    }
  });
  memoryModal.addEventListener("click", (e) => {
    if (e.target === memoryModal) closeMemoryModal();
  });

  camBtn.addEventListener("click", openCameraModal);
  cameraClose.addEventListener("click", closeCameraModal);
  cameraSnap.addEventListener("click", handleCameraSnap);
  cameraPcSnap.addEventListener("click", () => captureFromPcWebcam());
  cameraRetake.addEventListener("click", startCameraStream);
  cameraModal.addEventListener("click", (e) => {
    if (e.target === cameraModal) closeCameraModal();
  });
  attachmentRemove.addEventListener("click", clearAttachment);
  window.addEventListener("beforeunload", stopCameraStream);
  window.addEventListener("pagehide", () => {
    if (recording) reportBrowserMic(false);
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (recording) {
      cancelActiveMic();
      return;
    }
    if (!promptModal.classList.contains("hidden")) closePromptModal();
    if (!memoryModal.classList.contains("hidden")) closeMemoryModal();
    if (!cameraModal.classList.contains("hidden")) closeCameraModal();
  });

  // ---------- Boot ----------
  window.mic_pressed = mic_pressed;
  updateVoiceButton();
  updateBlurtButton();
  pollBlurts();
  setInterval(pollBlurts, 5000);
  loadState();
  initMicStatus();
  inputEl.focus();
})();
