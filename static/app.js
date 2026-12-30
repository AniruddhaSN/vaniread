/* VaniRead Frontend Logic — Upload, Searchable Languages, Synced Word Highlighting & Player */

const state = {
  languages: [],
  doc: null,
  targetLang: "kn",
  speed: 1.0,
  result: null,
  displayMode: "translated", // translated | side | original
  fontSizeRem: 1.32,
  autoScroll: true,
  wordsFlat: [], // [{ id, start, end, el }]
  activeWordIdx: -1,
  pollTimer: null,
  rafId: null,
};

const QUICK_CODES = ["kn", "hi", "ta", "te", "ml", "mr", "bn", "gu", "pa", "en-IN"];
const SPEEDS = [0.75, 1.0, 1.25, 1.5];

const $ = (id) => document.getElementById(id);

function showToast(msg, duration = 2800) {
  const el = $("toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => { el.hidden = true; }, duration);
}

function fmtTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const s = Math.floor(sec);
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, "0")}`;
}

function fmtSize(bytes) {
  if (!bytes) return "";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function getLang(code) {
  return state.languages.find((l) => l.code === code) || state.languages[0];
}

async function parseJsonSafe(res, fallbackMsg) {
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    return res.json();
  }
  const text = (await res.text()).trim();
  throw new Error(text && text.length < 180 ? text : fallbackMsg);
}

function setError(msg) {
  const box = $("error-box");
  if (!msg) {
    box.hidden = true;
    box.textContent = "";
    return;
  }
  box.textContent = msg;
  box.hidden = false;
}

/* ---------- Theme ---------- */
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("vaniread_theme", theme);
  document.querySelectorAll(".theme-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.themeChoice === theme);
  });
}

/* ---------- Languages ---------- */
async function loadLanguages() {
  const res = await fetch("/api/languages");
  const data = await res.json();
  state.languages = data.languages || [];
  renderQuickLangs();
  renderLangDropdown("");
  selectLanguage(state.targetLang);
}

function renderQuickLangs() {
  const wrap = $("quick-langs");
  wrap.innerHTML = "";
  for (const code of QUICK_CODES) {
    const lang = state.languages.find((l) => l.code === code);
    if (!lang) continue;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `lang-chip ${lang.code === state.targetLang ? "active" : ""}`;
    btn.dataset.code = lang.code;
    btn.innerHTML = `<span class="lang-chip-native">${lang.native}</span><span>${lang.name.replace(" (India)", "")}</span>`;
    btn.addEventListener("click", () => selectLanguage(lang.code));
    wrap.appendChild(btn);
  }
}

function renderLangDropdown(query) {
  const list = $("lang-list");
  list.innerHTML = "";
  const q = (query || "").trim().toLowerCase();

  const matches = state.languages.filter((l) => {
    if (!q) return true;
    return (
      l.name.toLowerCase().includes(q) ||
      l.native.toLowerCase().includes(q) ||
      l.code.toLowerCase().includes(q) ||
      (l.badge || "").toLowerCase().includes(q)
    );
  });

  if (!matches.length) {
    list.innerHTML = `<div class="history-empty">No languages match "${query}".</div>`;
    return;
  }

  const groups = [
    { key: "indian", label: "All 22 Scheduled Languages of India", items: matches.filter((l) => l.group === "indian") },
    { key: "regional", label: "More Regional Indian Languages", items: matches.filter((l) => l.group === "regional") },
    { key: "global", label: "English & World Languages", items: matches.filter((l) => l.group === "global") },
  ];

  for (const g of groups) {
    if (!g.items.length) continue;
    const hdr = document.createElement("div");
    hdr.className = "lang-group-header";
    hdr.textContent = g.label;
    list.appendChild(hdr);

    for (const lang of g.items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `lang-option ${lang.code === state.targetLang ? "active" : ""}`;
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", lang.code === state.targetLang ? "true" : "false");
      btn.innerHTML = `
        <span class="lang-option-left">
          <span class="lang-option-native">${lang.native}</span>
          <span class="lang-option-name">${lang.name}</span>
        </span>
        <span class="lang-option-badge">${lang.badge}</span>
      `;
      btn.addEventListener("click", () => {
        selectLanguage(lang.code);
        closeLangDropdown();
      });
      list.appendChild(btn);
    }
  }
}

function selectLanguage(code) {
  const lang = getLang(code);
  if (!lang) return;
  state.targetLang = lang.code;

  $("selected-native").textContent = lang.native;
  $("selected-name").textContent = lang.name;
  $("selected-badge").textContent = lang.badge;
  $("voice-note").textContent = lang.note || "";

  // Populate voice options
  const voiceSel = $("voice-select");
  voiceSel.innerHTML = "";
  for (const v of lang.voices || []) {
    const opt = document.createElement("option");
    opt.value = v.id;
    opt.textContent = `${v.label}${v.gender && v.gender !== "Neutral" ? ` (${v.gender})` : ""}`;
    voiceSel.appendChild(opt);
  }

  // Highlight quick chips & dropdown options
  document.querySelectorAll(".lang-chip").forEach((c) => {
    c.classList.toggle("active", c.dataset.code === lang.code);
  });
  renderLangDropdown($("lang-search-input").value);
  updateTranslateBanner();
  updateConvertButton();
}

function updateTranslateBanner() {
  const lang = getLang(state.targetLang);
  if (!lang) return;
  const checkbox = $("translate-checkbox");
  const headline = $("translate-headline");
  const sub = $("translate-sub");
  const src = state.doc?.detected_language;
  const srcBase = (src?.code || "en").split("-")[0].toLowerCase();
  const tgtBase = (lang.tx_code || lang.code).split("-")[0].toLowerCase();

  if (lang.mode === "audio_only") {
    checkbox.checked = false;
    checkbox.disabled = true;
    headline.textContent = `Read original ${lang.name} text`;
    sub.textContent = `Auto-translation into ${lang.name} isn't available via free API yet. Upload a ${lang.name} PDF to listen.`;
    return;
  }

  checkbox.disabled = false;
  if (state.doc && srcBase === tgtBase) {
    headline.textContent = `Already in ${lang.name} (no translation needed)`;
    sub.textContent = `We will speak your document directly in ${lang.name} with exact word highlighting.`;
  } else if (state.doc) {
    headline.textContent = `Auto-translate ${src.name} → ${lang.name}`;
    sub.textContent = `Turn off if you prefer hearing the original ${src.name} text read with this voice.`;
  } else {
    headline.textContent = `Auto-translate into ${lang.name}`;
    sub.textContent = `For example, add an English PDF and hear it translated & read aloud in ${lang.name}.`;
  }
}

function updateConvertButton() {
  const btn = $("convert-btn");
  const label = $("convert-btn-label");
  const lang = getLang(state.targetLang);
  if (!state.doc) {
    btn.disabled = true;
    label.textContent = "Upload a PDF to Convert";
    return;
  }
  btn.disabled = false;
  const doTx = $("translate-checkbox").checked && !($("translate-checkbox").disabled);
  const srcBase = (state.doc.detected_language?.code || "en").split("-")[0].toLowerCase();
  const tgtBase = (lang?.tx_code || lang?.code || "").split("-")[0].toLowerCase();
  if (doTx && srcBase !== tgtBase) {
    label.textContent = `Translate & Convert to ${lang.name} MP3`;
  } else {
    label.textContent = `Convert to ${lang.name} MP3`;
  }
}

function openLangDropdown() {
  $("lang-dropdown").hidden = false;
  $("lang-search-btn").setAttribute("aria-expanded", "true");
  setTimeout(() => $("lang-search-input").focus(), 20);
}

function closeLangDropdown() {
  $("lang-dropdown").hidden = true;
  $("lang-search-btn").setAttribute("aria-expanded", "false");
}

/* ---------- Source Document Loading ---------- */
function setInputTab(mode) {
  const isPdf = mode === "pdf";
  $("tab-pdf").classList.toggle("active", isPdf);
  $("tab-pdf").setAttribute("aria-selected", String(isPdf));
  $("tab-text").classList.toggle("active", !isPdf);
  $("tab-text").setAttribute("aria-selected", String(!isPdf));
  $("panel-pdf").hidden = !isPdf || Boolean(state.doc);
  $("panel-text").hidden = isPdf || Boolean(state.doc);
}

function showLoadedDoc(doc) {
  state.doc = doc;
  setError("");
  $("panel-pdf").hidden = true;
  $("panel-text").hidden = true;
  $("doc-ready").hidden = false;
  $("doc-title").textContent = doc.title;
  $("doc-stats").textContent = `${doc.page_count} page${doc.page_count === 1 ? "" : "s"} · ${doc.word_count.toLocaleString()} words · Detected: ${doc.detected_language?.name || "English"}`;
  $("doc-preview").textContent = doc.preview || "";

  const fromInput = $("page-from");
  const toInput = $("page-to");
  fromInput.min = 1;
  fromInput.max = doc.page_count;
  fromInput.value = 1;
  toInput.min = 1;
  toInput.max = doc.page_count;
  toInput.value = doc.page_count;
  $("page-range-row").hidden = doc.page_count <= 1;

  updateTranslateBanner();
  updateConvertButton();
  showToast(`Loaded "${doc.title}"`);
}

function clearLoadedDoc() {
  state.doc = null;
  $("doc-ready").hidden = true;
  $("pdf-file-input").value = "";
  const isPdf = $("tab-pdf").classList.contains("active");
  $("panel-pdf").hidden = !isPdf;
  $("panel-text").hidden = isPdf;
  updateTranslateBanner();
  updateConvertButton();
}

async function handlePdfUpload(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    setError("Please select a .pdf file.");
    return;
  }
  setError("");
  const fd = new FormData();
  fd.append("file", file);
  const dropTitle = $("dropzone").querySelector(".dropzone-title");
  const origHtml = dropTitle.innerHTML;
  dropTitle.textContent = "Reading PDF…";
  try {
    const res = await fetch("/api/upload", { method: "POST", body: fd });
    const data = await parseJsonSafe(res, "Could not read PDF.");
    if (!res.ok) throw new Error(data.detail || "Could not read PDF.");
    showLoadedDoc(data);
  } catch (err) {
    setError(err.message);
  } finally {
    dropTitle.innerHTML = origHtml;
  }
}

async function handleLoadSample() {
  setError("");
  const btn = $("load-sample-btn");
  btn.disabled = true;
  try {
    const res = await fetch("/api/sample", { method: "POST" });
    const data = await parseJsonSafe(res, "Could not load sample PDF.");
    if (!res.ok) throw new Error(data.detail || "Could not load sample PDF.");
    showLoadedDoc(data);
  } catch (err) {
    setError(err.message);
  } finally {
    btn.disabled = false;
  }
}

async function handleUseText() {
  const title = $("paste-title").value.trim() || "Pasted Text";
  const text = $("paste-body").value.trim();
  if (!text) {
    setError("Please paste some text first.");
    return;
  }
  setError("");
  try {
    const res = await fetch("/api/text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, text }),
    });
    const data = await parseJsonSafe(res, "Could not process text.");
    if (!res.ok) throw new Error(data.detail || "Could not process text.");
    showLoadedDoc(data);
  } catch (err) {
    setError(err.message);
  }
}

/* ---------- Conversion Job ---------- */
async function startConversion() {
  if (!state.doc) return;
  setError("");
  const btn = $("convert-btn");
  btn.disabled = true;
  $("progress-panel").hidden = false;
  $("progress-stage").textContent = "Starting conversion…";
  $("progress-pct").textContent = "5%";
  $("progress-fill").style.width = "5%";

  const payload = {
    doc_id: state.doc.doc_id,
    target_lang: state.targetLang,
    voice_id: $("voice-select").value || null,
    speed: state.speed,
    page_from: parseInt($("page-from").value, 10) || 1,
    page_to: parseInt($("page-to").value, 10) || state.doc.page_count,
    translate: $("translate-checkbox").checked && !$("translate-checkbox").disabled,
  };

  try {
    const res = await fetch("/api/convert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await parseJsonSafe(res, "Conversion failed to start.");
    if (!res.ok) throw new Error(data.detail || "Conversion failed to start.");
    pollJob(data.job_id);
  } catch (err) {
    setError(err.message);
    $("progress-panel").hidden = true;
    btn.disabled = false;
  }
}

function pollJob(jobId) {
  clearInterval(state.pollTimer);
  const check = async () => {
    try {
      const res = await fetch(`/api/jobs/${jobId}`);
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "Lost track of conversion job.");

      $("progress-stage").textContent = job.stage || "Working…";
      const pct = Math.max(5, Math.min(100, job.progress || 5));
      $("progress-pct").textContent = `${pct}%`;
      $("progress-fill").style.width = `${pct}%`;

      if (job.status === "done" && job.result) {
        clearInterval(state.pollTimer);
        $("progress-panel").hidden = true;
        updateConvertButton();
        loadHistory();
        openReader(job.result);
      } else if (job.status === "error") {
        clearInterval(state.pollTimer);
        $("progress-panel").hidden = true;
        updateConvertButton();
        setError(job.error || "Conversion failed. Please try again.");
      }
    } catch (err) {
      clearInterval(state.pollTimer);
      $("progress-panel").hidden = true;
      updateConvertButton();
      setError(err.message);
    }
  };
  check();
  state.pollTimer = setInterval(check, 650);
}

/* ---------- Reader View & Synced Word Highlighting ---------- */
function openReader(result) {
  state.result = result;
  state.activeWordIdx = -1;
  $("studio-view").hidden = true;
  $("reader-view").hidden = false;
  $("player-bar").hidden = false;

  const langInfo = result.target_lang || {};
  $("reader-title").textContent = result.title;
  const route = result.was_translated
    ? `${result.source_lang?.name || "Original"} → ${langInfo.name} (${langInfo.native})`
    : `${langInfo.name} (${langInfo.native})`;
  $("reader-meta").textContent = `${route} · ${result.voice_label} · ${result.word_count} words · ${fmtTime(result.duration)} · ${fmtSize(result.file_size)}`;
  $("reader-voice-chip").textContent = langInfo.badge || "Audio Ready";

  $("top-download-mp3").href = result.download_url;
  $("top-download-mp3").download = result.download_name;
  $("bar-download-mp3").href = result.download_url;
  $("bar-download-mp3").download = result.download_name;
  $("top-download-srt").href = result.srt_url;

  // Toggle side-by-side button visibility if document wasn't translated
  const sideBtn = document.querySelector('[data-display-mode="side"]');
  const origBtn = document.querySelector('[data-display-mode="original"]');
  sideBtn.hidden = !result.was_translated;
  origBtn.hidden = !result.was_translated;
  if (!result.was_translated && state.displayMode !== "translated") {
    state.displayMode = "translated";
  }
  updateDisplayModeButtons();

  renderReadingSheet();

  // Setup audio element
  const audio = $("audio-el");
  audio.src = result.audio_url;
  audio.playbackRate = 1.0;
  $("live-speed-btn").textContent = "1×";
  $("time-current").textContent = "0:00";
  $("time-total").textContent = fmtTime(result.duration);
  $("seek-slider").max = result.duration || 100;
  $("seek-slider").value = 0;
  setPlayingUI(false);

  window.scrollTo({ top: 0, behavior: "smooth" });
  if (result.truncated) {
    showToast("Converted the first 6,000 words. Use page ranges for later chapters.", 5000);
  }
}

function updateDisplayModeButtons() {
  document.querySelectorAll("[data-display-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.displayMode === state.displayMode);
  });
}

function renderReadingSheet() {
  const container = $("reading-content");
  const result = state.result;
  if (!result) return;

  container.innerHTML = "";
  container.classList.toggle("side-mode", state.displayMode === "side");
  container.style.setProperty("--reader-font-size", `${state.fontSizeRem}rem`);

  const fontClass = result.target_lang?.font_class || "script-latin";
  const isRtl = Boolean(result.target_lang?.rtl);
  state.wordsFlat = [];

  let lastPage = null;
  for (const para of result.paragraphs || []) {
    if (para.page !== lastPage) {
      const div = document.createElement("div");
      div.className = "page-divider";
      div.textContent = `Page ${para.page}`;
      container.appendChild(div);
      lastPage = para.page;
    }

    if (state.displayMode === "original") {
      const pEl = document.createElement("p");
      pEl.className = "para-block script-latin";
      pEl.textContent = para.original || para.translated;
      container.appendChild(pEl);
      continue;
    }

    const buildWordSpanGroup = () => {
      const targetWrap = document.createElement("div");
      targetWrap.className = fontClass;
      if (isRtl) targetWrap.dir = "rtl";
      const words = para.words || [];
      words.forEach((w, idx) => {
        const span = document.createElement("span");
        span.className = "word";
        span.textContent = w.text;
        span.dataset.start = w.start;
        span.addEventListener("click", () => seekToWord(w.start));
        targetWrap.appendChild(span);
        if (idx < words.length - 1) {
          targetWrap.appendChild(document.createTextNode(" "));
        }
        state.wordsFlat.push({
          id: w.id,
          start: w.start,
          end: w.end,
          el: span,
        });
      });
      return targetWrap;
    };

    if (state.displayMode === "side") {
      const row = document.createElement("div");
      row.className = "para-block side-grid";
      const origDiv = document.createElement("div");
      origDiv.className = "para-orig";
      origDiv.textContent = para.original;
      row.appendChild(buildWordSpanGroup());
      row.appendChild(origDiv);
      container.appendChild(row);
    } else {
      const pEl = document.createElement("div");
      pEl.className = "para-block";
      pEl.appendChild(buildWordSpanGroup());
      container.appendChild(pEl);
    }
  }

  // Re-apply highlight at current playback timestamp
  highlightAtTime($("audio-el").currentTime || 0, false);
}

function seekToWord(sec) {
  const audio = $("audio-el");
  audio.currentTime = Math.max(0, sec);
  highlightAtTime(audio.currentTime, false);
  if (audio.paused) {
    audio.play().catch(() => {});
  }
}

function findWordIndexAtTime(t) {
  const arr = state.wordsFlat;
  if (!arr.length) return -1;
  let lo = 0;
  let hi = arr.length - 1;
  let candidate = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (arr[mid].start <= t) {
      candidate = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return candidate;
}

function highlightAtTime(t, allowScroll = true) {
  const arr = state.wordsFlat;
  if (!arr.length) return;
  const idx = findWordIndexAtTime(t);
  if (idx === state.activeWordIdx) return;

  const prev = state.activeWordIdx;
  if (prev >= 0 && prev < arr.length) {
    arr[prev].el.classList.remove("word-active");
  }
  // Update past styling cleanly around jump range
  if (Math.abs(idx - prev) > 1 || prev === -1) {
    for (let i = 0; i < arr.length; i++) {
      arr[i].el.classList.toggle("word-past", idx >= 0 && i < idx);
    }
  } else if (idx > prev && prev >= 0) {
    arr[prev].el.classList.add("word-past");
  } else if (idx < prev && idx >= 0) {
    for (let i = idx; i <= prev; i++) {
      arr[i].el.classList.remove("word-past");
    }
  }

  state.activeWordIdx = idx;
  if (idx >= 0 && idx < arr.length) {
    const el = arr[idx].el;
    el.classList.remove("word-past");
    el.classList.add("word-active");
    if (allowScroll && state.autoScroll) {
      const rect = el.getBoundingClientRect();
      const topBound = 110;
      const bottomBound = window.innerHeight - 130;
      if (rect.top < topBound || rect.bottom > bottomBound) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }
  }
}

function syncLoop() {
  const audio = $("audio-el");
  if (!audio.paused) {
    const t = audio.currentTime;
    highlightAtTime(t, true);
    $("time-current").textContent = fmtTime(t);
    $("seek-slider").value = t;
    state.rafId = requestAnimationFrame(syncLoop);
  }
}

function setPlayingUI(isPlaying) {
  $("play-icon").hidden = isPlaying;
  $("pause-icon").hidden = !isPlaying;
  $("play-pause-btn").setAttribute("aria-label", isPlaying ? "Pause audio" : "Play audio");
}

function backToStudio() {
  const audio = $("audio-el");
  audio.pause();
  cancelAnimationFrame(state.rafId);
  $("reader-view").hidden = true;
  $("player-bar").hidden = true;
  $("studio-view").hidden = false;
  window.scrollTo({ top: 0, behavior: "smooth" });
}

/* ---------- Library History Drawer ---------- */
async function loadHistory() {
  try {
    const res = await fetch("/api/history");
    const data = await res.json();
    const items = data.items || [];
    $("history-count").textContent = String(items.length);
    const list = $("history-list");
    list.innerHTML = "";
    if (!items.length) {
      list.innerHTML = `<div class="history-empty">Your converted MP3s will appear here for easy replay and download.</div>`;
      return;
    }
    for (const item of items) {
      const card = document.createElement("div");
      card.className = "history-card";
      const langDesc = item.was_translated
        ? `${item.source_lang_name} → ${item.target_lang_name}`
        : item.target_lang_name;
      card.innerHTML = `
        <h3 class="history-title">${escapeHtml(item.title)}</h3>
        <p class="history-meta">${escapeHtml(langDesc)} (${escapeHtml(item.target_lang_native)}) · ${fmtTime(item.duration)} · ${fmtSize(item.file_size)}</p>
        <div class="history-actions">
          <button type="button" class="btn btn-primary btn-sm" data-open="${item.job_id}">Listen &amp; Read</button>
          <a class="btn btn-secondary btn-sm" href="/api/download/${item.job_id}" download>MP3</a>
          <button type="button" class="btn btn-ghost btn-sm" data-del="${item.job_id}">Delete</button>
        </div>
      `;
      card.querySelector(`[data-open="${item.job_id}"]`).addEventListener("click", async () => {
        const r = await fetch(`/api/jobs/${item.job_id}`);
        const j = await r.json();
        if (j.result) {
          closeDrawer();
          openReader(j.result);
        }
      });
      card.querySelector(`[data-del="${item.job_id}"]`).addEventListener("click", async () => {
        await fetch(`/api/history/${item.job_id}`, { method: "DELETE" });
        loadHistory();
      });
      list.appendChild(card);
    }
  } catch {
    // Ignore silently
  }
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function openDrawer() {
  loadHistory();
  $("drawer-backdrop").hidden = false;
  $("history-drawer").hidden = false;
}

function closeDrawer() {
  $("drawer-backdrop").hidden = true;
  $("history-drawer").hidden = true;
}

/* ---------- Event Wiring ---------- */
function init() {
  applyTheme(localStorage.getItem("vaniread_theme") || "paper");

  document.querySelectorAll(".theme-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.themeChoice));
  });

  $("brand-home-btn").addEventListener("click", backToStudio);
  $("back-to-studio-btn").addEventListener("click", backToStudio);
  $("open-history-btn").addEventListener("click", openDrawer);
  $("close-history-btn").addEventListener("click", closeDrawer);
  $("drawer-backdrop").addEventListener("click", closeDrawer);

  // Source tabs
  $("tab-pdf").addEventListener("click", () => setInputTab("pdf"));
  $("tab-text").addEventListener("click", () => setInputTab("text"));
  $("change-doc-btn").addEventListener("click", clearLoadedDoc);
  $("load-sample-btn").addEventListener("click", handleLoadSample);
  $("use-text-btn").addEventListener("click", handleUseText);

  // Drag & drop PDF
  const dz = $("dropzone");
  const fileInput = $("pdf-file-input");
  dz.addEventListener("click", () => fileInput.click());
  dz.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files?.[0]) handlePdfUpload(fileInput.files[0]);
  });
  ["dragenter", "dragover"].forEach((evt) => {
    dz.addEventListener(evt, (e) => { e.preventDefault(); dz.classList.add("drag-over"); });
  });
  ["dragleave", "drop"].forEach((evt) => {
    dz.addEventListener(evt, (e) => { e.preventDefault(); dz.classList.remove("drag-over"); });
  });
  dz.addEventListener("drop", (e) => {
    const file = e.dataTransfer?.files?.[0];
    if (file) handlePdfUpload(file);
  });

  // Language dropdown
  $("lang-search-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    if ($("lang-dropdown").hidden) openLangDropdown();
    else closeLangDropdown();
  });
  $("lang-search-input").addEventListener("input", (e) => renderLangDropdown(e.target.value));
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#lang-dropdown") && !e.target.closest("#lang-search-btn")) {
      closeLangDropdown();
    }
  });

  $("translate-checkbox").addEventListener("change", updateConvertButton);

  // Speed selector in studio
  document.querySelectorAll(".speed-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.speed = parseFloat(pill.dataset.speed);
      document.querySelectorAll(".speed-pill").forEach((p) => p.classList.toggle("active", p === pill));
    });
  });

  $("convert-btn").addEventListener("click", startConversion);

  // Reader display modes & font size
  document.querySelectorAll("[data-display-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.displayMode = btn.dataset.displayMode;
      updateDisplayModeButtons();
      renderReadingSheet();
    });
  });
  $("font-dec-btn").addEventListener("click", () => {
    state.fontSizeRem = Math.max(0.95, +(state.fontSizeRem - 0.12).toFixed(2));
    $("reading-content").style.setProperty("--reader-font-size", `${state.fontSizeRem}rem`);
  });
  $("font-inc-btn").addEventListener("click", () => {
    state.fontSizeRem = Math.min(2.2, +(state.fontSizeRem + 0.12).toFixed(2));
    $("reading-content").style.setProperty("--reader-font-size", `${state.fontSizeRem}rem`);
  });

  // Audio Player controls
  const audio = $("audio-el");
  $("play-pause-btn").addEventListener("click", () => {
    if (audio.paused) audio.play().catch(() => {});
    else audio.pause();
  });
  audio.addEventListener("play", () => {
    setPlayingUI(true);
    cancelAnimationFrame(state.rafId);
    state.rafId = requestAnimationFrame(syncLoop);
  });
  audio.addEventListener("pause", () => {
    setPlayingUI(false);
    cancelAnimationFrame(state.rafId);
  });
  audio.addEventListener("loadedmetadata", () => {
    if (Number.isFinite(audio.duration) && audio.duration > 0) {
      $("seek-slider").max = audio.duration;
      $("time-total").textContent = fmtTime(audio.duration);
    }
  });
  audio.addEventListener("ended", () => {
    setPlayingUI(false);
    cancelAnimationFrame(state.rafId);
    $("seek-slider").value = $("seek-slider").max;
    $("time-current").textContent = $("time-total").textContent;
  });

  $("seek-slider").addEventListener("input", (e) => {
    const val = parseFloat(e.target.value);
    audio.currentTime = val;
    $("time-current").textContent = fmtTime(val);
    highlightAtTime(val, true);
  });
  $("skip-back-btn").addEventListener("click", () => {
    audio.currentTime = Math.max(0, audio.currentTime - 10);
    highlightAtTime(audio.currentTime, true);
    $("time-current").textContent = fmtTime(audio.currentTime);
    $("seek-slider").value = audio.currentTime;
  });
  $("skip-fwd-btn").addEventListener("click", () => {
    audio.currentTime = Math.min(audio.duration || 0, audio.currentTime + 10);
    highlightAtTime(audio.currentTime, true);
    $("time-current").textContent = fmtTime(audio.currentTime);
    $("seek-slider").value = audio.currentTime;
  });

  $("live-speed-btn").addEventListener("click", () => {
    const cur = SPEEDS.indexOf(audio.playbackRate);
    const next = SPEEDS[(cur + 1) % SPEEDS.length];
    audio.playbackRate = next;
    $("live-speed-btn").textContent = `${next}×`;
  });

  $("autoscroll-btn").addEventListener("click", () => {
    state.autoScroll = !state.autoScroll;
    $("autoscroll-btn").classList.toggle("active-toggle", state.autoScroll);
    showToast(state.autoScroll ? "Auto-scroll enabled" : "Auto-scroll paused");
  });

  // Spacebar play/pause when inside Reader view
  document.addEventListener("keydown", (e) => {
    if ($("reader-view").hidden) return;
    if (["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(document.activeElement?.tagName)) return;
    if (e.code === "Space") {
      e.preventDefault();
      if (audio.paused) audio.play().catch(() => {});
      else audio.pause();
    }
  });

  loadLanguages();
  loadHistory();
}

document.addEventListener("DOMContentLoaded", init);
