/* VaniRead Frontend Logic — Login ID + Password, Upload, Languages, Synced Highlighting, Private History (View/Edit/Delete/MP3) */

const state = {
  user: null,
  authPanel: "login", // login | register
  languages: [],
  doc: null,
  analysis: null,
  convMode: "separate", // separate | full
  selectedSectionIds: new Set(),
  targetLang: "kn",
  speed: 1.0,
  result: null,
  playlist: [],
  playlistIdx: 0,
  zipUrl: null,
  displayMode: "translated",
  fontSizeRem: 1.32,
  autoScroll: true,
  wordsFlat: [],
  activeWordIdx: -1,
  pollTimer: null,
  rafId: null,
  editingJobId: null,
  deletingJobId: null,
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

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function parseJsonSafe(res, fallbackMsg) {
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    return res.json();
  }
  const text = (await res.text()).trim();
  throw new Error(text && text.length < 180 ? text : fallbackMsg);
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, { credentials: "same-origin", ...options });
  if (res.status === 401 && !url.startsWith("/api/auth/")) {
    showAuthView("Your session ended. Please sign in again to continue.");
    throw new Error("Please sign in to continue.");
  }
  return res;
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

function setAuthError(msg) {
  const box = $("auth-error-box");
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

/* ---------- Auth Gate: Login ID + Password ---------- */
function setAuthPanel(panel) {
  state.authPanel = panel;
  $("auth-tab-login").classList.toggle("active", panel === "login");
  $("auth-tab-login").setAttribute("aria-selected", String(panel === "login"));
  $("auth-tab-register").classList.toggle("active", panel === "register");
  $("auth-tab-register").setAttribute("aria-selected", String(panel === "register"));

  $("auth-panel-login").hidden = panel !== "login";
  $("auth-panel-register").hidden = panel !== "register";
  setAuthError("");
}

function showAuthView(message = "") {
  state.user = null;
  clearInterval(state.pollTimer);
  const audio = $("audio-el");
  if (audio) audio.pause();
  cancelAnimationFrame(state.rafId);
  closeDrawer();

  $("auth-view").hidden = false;
  $("studio-view").hidden = true;
  $("reader-view").hidden = true;
  $("player-bar").hidden = true;
  $("open-history-btn").hidden = true;
  $("user-pill-btn").hidden = true;

  setAuthPanel("login");
  setAuthError(message);
}

function showSignedInApp(user) {
  state.user = user;
  const label = user.display_name || user.login_id || "Account";
  const initial = (label.replace(/[^a-zA-Z0-9]/g, "")[0] || "U").toUpperCase();
  $("user-avatar").textContent = initial;
  $("user-pill-name").textContent = label;
  $("drawer-user-name").textContent = label;
  $("drawer-user-id").textContent = `ID: ${user.login_id}`;

  $("auth-view").hidden = true;
  $("studio-view").hidden = false;
  $("open-history-btn").hidden = false;
  $("user-pill-btn").hidden = false;
  setAuthError("");
  window.scrollTo({ top: 0, behavior: "instant" });

  loadLanguages();
  loadHistory();
}

async function handleLogin() {
  setAuthError("");
  const loginId = $("login-id-input").value.trim();
  const password = $("login-password-input").value;
  if (!loginId || !password) {
    setAuthError("Please enter both your Login ID and password.");
    return;
  }
  const btn = $("login-submit-btn");
  btn.disabled = true;
  btn.textContent = "Signing in…";
  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ login_id: loginId, password }),
    });
    const data = await parseJsonSafe(res, "Could not sign in.");
    if (!res.ok) throw new Error(data.detail || "Invalid Login ID or password.");
    showToast(`Welcome back, ${data.user.display_name}!`);
    showSignedInApp(data.user);
  } catch (err) {
    setAuthError(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Sign In";
  }
}

async function handleRegister() {
  setAuthError("");
  const loginId = $("reg-id-input").value.trim();
  const displayName = $("reg-name-input").value.trim();
  const password = $("reg-password-input").value;
  const confirm = $("reg-password-confirm").value;

  if (!loginId) return setAuthError("Please choose a Login ID.");
  if (password.length < 6) return setAuthError("Password must be at least 6 characters.");
  if (password !== confirm) return setAuthError("Passwords do not match.");

  const btn = $("reg-submit-btn");
  btn.disabled = true;
  btn.textContent = "Creating account…";
  try {
    const res = await fetch("/api/auth/register", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        login_id: loginId,
        password,
        display_name: displayName,
      }),
    });
    const data = await parseJsonSafe(res, "Could not create account.");
    if (!res.ok) throw new Error(data.detail || "Could not create account.");
    showToast("Account created! Welcome to VaniRead.");
    showSignedInApp(data.user);
  } catch (err) {
    setAuthError(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Create Account & Sign In";
  }
}

async function handleLogout() {
  try {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
  } catch {
    // ignore
  }
  state.doc = null;
  state.result = null;
  clearLoadedDoc();
  showAuthView("");
  showToast("Signed out.");
}

async function bootstrapAuth() {
  try {
    const meRes = await fetch("/api/auth/me", { credentials: "same-origin" });
    if (meRes.ok) {
      const data = await meRes.json();
      if (data.user) {
        showSignedInApp(data.user);
        return;
      }
    }
  } catch {
    // fall through
  }
  showAuthView("");
}

/* ---------- Languages ---------- */
async function loadLanguages() {
  if (state.languages.length) return;
  const res = await fetch("/api/languages");
  const data = await parseJsonSafe(res, "Could not load languages.");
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
    list.innerHTML = `<div class="history-empty">No languages match "${escapeHtml(query)}".</div>`;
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

  const voiceSel = $("voice-select");
  voiceSel.innerHTML = "";
  for (const v of lang.voices || []) {
    const opt = document.createElement("option");
    opt.value = v.id;
    opt.textContent = `${v.label}${v.gender && v.gender !== "Neutral" ? ` (${v.gender})` : ""}`;
    voiceSel.appendChild(opt);
  }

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

function getAllAnalysisSections() {
  if (!state.analysis) return [];
  return [...(state.analysis.sections || []), ...(state.analysis.ignored_sections || [])];
}

function getCheckedSections() {
  return getAllAnalysisSections().filter((s) => state.selectedSectionIds.has(s.id));
}

function setConvMode(mode) {
  state.convMode = mode === "full" ? "full" : "separate";
  $("mode-separate-btn").classList.toggle("active", state.convMode === "separate");
  $("mode-separate-btn").setAttribute("aria-checked", String(state.convMode === "separate"));
  $("mode-full-btn").classList.toggle("active", state.convMode === "full");
  $("mode-full-btn").setAttribute("aria-checked", String(state.convMode === "full"));
  updateConvertButton();
}

function renderSectionList(containerId, items) {
  const wrap = $(containerId);
  wrap.innerHTML = "";
  for (const sec of items) {
    const checked = state.selectedSectionIds.has(sec.id);
    const label = document.createElement("label");
    label.className = `section-item ${checked ? "is-checked" : ""}`;
    const meta = [sec.page_label, `${sec.word_count} words`, `~${fmtTime(sec.est_seconds)}`].filter(Boolean).join(" · ");
    label.innerHTML = `
      <input type="checkbox" data-sec-id="${escapeHtml(sec.id)}" ${checked ? "checked" : ""} />
      <div class="section-item-body">
        <div class="section-item-title">${escapeHtml(sec.title)}</div>
        <div class="section-item-meta">${escapeHtml(meta)}</div>
        <div class="section-item-preview">${escapeHtml(sec.preview)}</div>
      </div>
    `;
    const cb = label.querySelector("input");
    cb.addEventListener("change", () => {
      if (cb.checked) state.selectedSectionIds.add(sec.id);
      else state.selectedSectionIds.delete(sec.id);
      label.classList.toggle("is-checked", cb.checked);
      updateSectionCountLabel();
      updateConvertButton();
    });
    wrap.appendChild(label);
  }
}

function updateSectionCountLabel() {
  const count = getCheckedSections().length;
  const totalWords = getCheckedSections().reduce((acc, s) => acc + (s.word_count || 0), 0);
  $("section-count-label").textContent = `${count} selected · ${totalWords.toLocaleString()} words`;
}

function renderAnalysis(analysis) {
  state.analysis = analysis || null;
  const panel = $("analysis-panel");
  if (!analysis || (!analysis.sections?.length && !analysis.ignored_sections?.length)) {
    panel.hidden = true;
    $("page-range-row").hidden = !(state.doc && state.doc.page_count > 1);
    return;
  }

  panel.hidden = false;
  $("page-range-row").hidden = true;
  $("analysis-engine-badge").textContent = analysis.engine_label || "Smart Auto-Analysis";
  $("analysis-type-chip").textContent = analysis.doc_type_label || "Topics";
  $("analysis-summary").textContent = analysis.summary || "";
  $("mode-separate-title").textContent = analysis.doc_type === "qa"
    ? "Separate Audio per Q&A"
    : "Separate Audio per Topic";

  state.selectedSectionIds = new Set((analysis.sections || []).map((s) => s.id));
  renderSectionList("section-list", analysis.sections || []);

  const ignored = analysis.ignored_sections || [];
  const ignDetails = $("ignored-details");
  if (ignored.length) {
    ignDetails.hidden = false;
    $("ignored-summary").textContent = `Ignored unrelated sections (${ignored.length}) · click to review`;
    renderSectionList("ignored-list", ignored);
  } else {
    ignDetails.hidden = true;
  }

  setConvMode((analysis.sections || []).length >= 2 ? "separate" : "full");
  updateSectionCountLabel();
  updateConvertButton();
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

  const hasAnalysis = Boolean(state.analysis && getAllAnalysisSections().length);
  const checkedCount = hasAnalysis ? getCheckedSections().length : 1;
  if (hasAnalysis && checkedCount === 0) {
    btn.disabled = true;
    label.textContent = "Select at least 1 topic or Q&A";
    return;
  }

  btn.disabled = false;
  const doTx = $("translate-checkbox").checked && !($("translate-checkbox").disabled);
  const srcBase = (state.doc.detected_language?.code || "en").split("-")[0].toLowerCase();
  const tgtBase = (lang?.tx_code || lang?.code || "").split("-")[0].toLowerCase();
  const willTranslate = doTx && srcBase !== tgtBase;

  if (hasAnalysis && state.convMode === "separate" && checkedCount > 1) {
    const noun = state.analysis.doc_type === "qa" ? "Q&A" : "Topic";
    label.textContent = willTranslate
      ? `Create ${checkedCount} Separate ${lang.name} ${noun} MP3s`
      : `Create ${checkedCount} Separate ${noun} MP3s`;
  } else if (willTranslate) {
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

  renderAnalysis(doc.analysis || null);
  updateTranslateBanner();
  updateConvertButton();
  showToast(`Loaded "${doc.title}"`);
}

function clearLoadedDoc() {
  state.doc = null;
  state.analysis = null;
  state.selectedSectionIds = new Set();
  $("doc-ready").hidden = true;
  $("analysis-panel").hidden = true;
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
  dropTitle.textContent = "Analyzing PDF…";
  try {
    const res = await apiFetch("/api/upload", { method: "POST", body: fd });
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
    const res = await apiFetch("/api/sample", { method: "POST" });
    const data = await parseJsonSafe(res, "Could not load sample PDF.");
    if (!res.ok) throw new Error(data.detail || "Could not load sample PDF.");
    showLoadedDoc(data);
  } catch (err) {
    setError(err.message);
  } finally {
    btn.disabled = false;
  }
}

async function handleLoadSampleQa() {
  setError("");
  const btn = $("load-sample-qa-btn");
  btn.disabled = true;
  try {
    const res = await apiFetch("/api/sample-qa", { method: "POST" });
    const data = await parseJsonSafe(res, "Could not load sample Q&A PDF.");
    if (!res.ok) throw new Error(data.detail || "Could not load sample Q&A PDF.");
    showLoadedDoc(data);
  } catch (err) {
    setError(err.message);
  } finally {
    btn.disabled = false;
  }
}

async function handleReanalyze() {
  if (!state.doc) return;
  const btn = $("reanalyze-btn");
  btn.disabled = true;
  btn.textContent = "Analyzing…";
  try {
    const res = await apiFetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ doc_id: state.doc.doc_id }),
    });
    const data = await parseJsonSafe(res, "Could not analyze document.");
    if (!res.ok) throw new Error(data.detail || "Could not analyze document.");
    renderAnalysis(data.analysis);
    showToast("Analysis refreshed.");
  } catch (err) {
    setError(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Re-analyze";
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
    const res = await apiFetch("/api/text", {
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

/* ---------- Conversion Job (Full OR Separate Topic / Q&A MP3s) ---------- */
async function startConversion() {
  if (!state.doc) return;
  setError("");

  const hasAnalysis = Boolean(state.analysis && getAllAnalysisSections().length);
  const selectedSections = hasAnalysis ? getCheckedSections() : [];
  if (hasAnalysis && !selectedSections.length) {
    setError("Please select at least one topic or question to convert.");
    return;
  }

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
    mode: hasAnalysis ? state.convMode : "full",
    sections: hasAnalysis
      ? selectedSections.map((s) => ({ title: s.title, paragraphs: s.paragraphs }))
      : null,
  };

  try {
    const res = await apiFetch("/api/convert", {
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
      const res = await apiFetch(`/api/jobs/${jobId}`);
      const job = await parseJsonSafe(res, "Lost track of conversion job.");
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
        const tracks = job.tracks && job.tracks.length ? job.tracks : [job.result];
        openReader(job.result, tracks, job.zip_url || null);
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

/* ---------- Reader View, Playlist Bar & Synced Word Highlighting ---------- */
function renderPlaylistBar() {
  const bar = $("playlist-bar");
  const tracks = state.playlist || [];
  if (tracks.length <= 1) {
    bar.hidden = true;
    return;
  }
  bar.hidden = false;
  $("playlist-status").textContent = `Audio ${state.playlistIdx + 1} of ${tracks.length}`;
  $("prev-track-btn").disabled = state.playlistIdx <= 0;
  $("next-track-btn").disabled = state.playlistIdx >= tracks.length - 1;
  if (state.zipUrl) {
    $("download-all-zip").hidden = false;
    $("download-all-zip").href = state.zipUrl;
  } else {
    $("download-all-zip").hidden = true;
  }

  const chips = $("playlist-chips");
  chips.innerHTML = "";
  tracks.forEach((tr, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `playlist-chip ${idx === state.playlistIdx ? "active" : ""}`;
    btn.textContent = `${idx + 1}. ${tr.title}`;
    btn.title = tr.title;
    btn.addEventListener("click", () => {
      state.playlistIdx = idx;
      openReader(tracks[idx], tracks, state.zipUrl, true);
    });
    chips.appendChild(btn);
  });
}

function openReader(result, tracks = null, zipUrl = null, keepScroll = false) {
  if (tracks && tracks.length) {
    state.playlist = tracks;
    const foundIdx = tracks.findIndex((t) => t.job_id === result.job_id);
    state.playlistIdx = foundIdx >= 0 ? foundIdx : 0;
    state.zipUrl = zipUrl || result.zip_url || null;
  } else {
    state.playlist = [result];
    state.playlistIdx = 0;
    state.zipUrl = result.zip_url || null;
  }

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

  const sideBtn = document.querySelector('[data-display-mode="side"]');
  const origBtn = document.querySelector('[data-display-mode="original"]');
  sideBtn.hidden = !result.was_translated;
  origBtn.hidden = !result.was_translated;
  if (!result.was_translated && state.displayMode !== "translated") {
    state.displayMode = "translated";
  }
  updateDisplayModeButtons();
  renderPlaylistBar();
  renderReadingSheet();

  const audio = $("audio-el");
  audio.src = result.audio_url;
  audio.playbackRate = 1.0;
  $("live-speed-btn").textContent = "1×";
  $("time-current").textContent = "0:00";
  $("time-total").textContent = fmtTime(result.duration);
  $("seek-slider").max = result.duration || 100;
  $("seek-slider").value = 0;
  setPlayingUI(false);

  if (!keepScroll) {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  if (result.truncated) {
    showToast("Converted the first 6,000 words of this track.", 5000);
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
        state.wordsFlat.push({ id: w.id, start: w.start, end: w.end, el: span });
      });
      return targetWrap;
    };

    if (state.displayMode === "side") {
      const row = document.createElement("div");
      row.className = "para-block side-grid";
      const origDiv = document.createElement("div");
      origDiv.className = "para-orig";
      origDiv.dir = "auto";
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

  highlightAtTime($("audio-el").currentTime || 0, false);
}

function seekToWord(sec) {
  const audio = $("audio-el");
  audio.currentTime = Math.max(0, sec);
  highlightAtTime(audio.currentTime, false);
  if (audio.paused) audio.play().catch(() => {});
}

function findWordIndexAtTime(t) {
  const arr = state.wordsFlat;
  if (!arr.length) return -1;
  let lo = 0, hi = arr.length - 1, candidate = -1;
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
  if (prev >= 0 && prev < arr.length) arr[prev].el.classList.remove("word-active");
  if (Math.abs(idx - prev) > 1 || prev === -1) {
    for (let i = 0; i < arr.length; i++) arr[i].el.classList.toggle("word-past", idx >= 0 && i < idx);
  } else if (idx > prev && prev >= 0) {
    arr[prev].el.classList.add("word-past");
  } else if (idx < prev && idx >= 0) {
    for (let i = idx; i <= prev; i++) arr[i].el.classList.remove("word-past");
  }

  state.activeWordIdx = idx;
  if (idx >= 0 && idx < arr.length) {
    const el = arr[idx].el;
    el.classList.remove("word-past");
    el.classList.add("word-active");
    if (allowScroll && state.autoScroll) {
      const rect = el.getBoundingClientRect();
      if (rect.top < 110 || rect.bottom > window.innerHeight - 130) {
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
  if (!state.user) return;
  const audio = $("audio-el");
  audio.pause();
  cancelAnimationFrame(state.rafId);
  $("reader-view").hidden = true;
  $("player-bar").hidden = true;
  $("studio-view").hidden = false;
  window.scrollTo({ top: 0, behavior: "smooth" });
}

/* ---------- Private Library History (View / Edit / Delete / MP3) ---------- */
async function loadHistory() {
  if (!state.user) return;
  try {
    const res = await apiFetch("/api/history");
    const data = await parseJsonSafe(res, "Could not load library.");
    const items = data.items || [];
    $("history-count").textContent = String(items.length);
    const list = $("history-list");
    list.innerHTML = "";
    if (!items.length) {
      list.innerHTML = `<div class="history-empty">Your private converted MP3s will appear here. Only you can see them.</div>`;
      return;
    }

    for (const item of items) {
      const card = document.createElement("div");
      card.className = "history-card";
      const langDesc = item.was_translated
        ? `${item.source_lang_name} → ${item.target_lang_name}`
        : item.target_lang_name;

      const isEditing = state.editingJobId === item.job_id;
      const isDeleting = state.deletingJobId === item.job_id;

      card.innerHTML = `
        <h3 class="history-title">${escapeHtml(item.title)}</h3>
        <p class="history-meta">${escapeHtml(langDesc)} (${escapeHtml(item.target_lang_native)}) · ${fmtTime(item.duration)} · ${fmtSize(item.file_size)}</p>
        <div class="history-actions">
          <button type="button" class="btn btn-primary btn-sm" data-open="${item.job_id}">Listen</button>
          <a class="btn btn-secondary btn-sm" href="${item.download_url}" download="${escapeHtml(item.download_name || '')}">Download MP3</a>
          <button type="button" class="btn btn-ghost btn-sm" data-edit="${item.job_id}">Edit</button>
          <button type="button" class="btn btn-ghost btn-sm" data-del-ask="${item.job_id}">Delete</button>
        </div>
        ${isEditing ? `
          <div class="history-edit-row">
            <input type="text" class="text-input" maxlength="120" data-edit-input="${item.job_id}" value="${escapeHtml(item.title)}" />
            <div class="history-row-btns">
              <button type="button" class="btn btn-primary btn-sm" data-edit-save="${item.job_id}">Save</button>
              <button type="button" class="btn btn-ghost btn-sm" data-edit-cancel="${item.job_id}">Cancel</button>
            </div>
          </div>
        ` : ""}
        ${isDeleting ? `
          <div class="history-confirm-row">
            <p>Delete this conversion and its MP3 permanently?</p>
            <div class="history-row-btns">
              <button type="button" class="btn btn-danger btn-sm" data-del-confirm="${item.job_id}">Yes, Delete</button>
              <button type="button" class="btn btn-ghost btn-sm" data-del-cancel="${item.job_id}">Cancel</button>
            </div>
          </div>
        ` : ""}
      `;

      card.querySelector(`[data-open="${item.job_id}"]`).addEventListener("click", async () => {
        const r = await apiFetch(`/api/jobs/${item.job_id}`);
        const j = await parseJsonSafe(r, "Could not open conversion.");
        if (j.result) {
          closeDrawer();
          openReader(j.result);
        }
      });

      card.querySelector(`[data-edit="${item.job_id}"]`).addEventListener("click", () => {
        state.deletingJobId = null;
        state.editingJobId = isEditing ? null : item.job_id;
        loadHistory();
      });

      card.querySelector(`[data-del-ask="${item.job_id}"]`).addEventListener("click", () => {
        state.editingJobId = null;
        state.deletingJobId = isDeleting ? null : item.job_id;
        loadHistory();
      });

      if (isEditing) {
        const inp = card.querySelector(`[data-edit-input="${item.job_id}"]`);
        setTimeout(() => inp?.focus(), 20);
        card.querySelector(`[data-edit-cancel="${item.job_id}"]`).addEventListener("click", () => {
          state.editingJobId = null;
          loadHistory();
        });
        card.querySelector(`[data-edit-save="${item.job_id}"]`).addEventListener("click", async () => {
          const newTitle = inp.value.trim();
          if (!newTitle) return showToast("Title cannot be empty.");
          const r = await apiFetch(`/api/history/${item.job_id}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: newTitle }),
          });
          const updated = await parseJsonSafe(r, "Could not update title.");
          if (!r.ok) return showToast(updated.detail || "Could not update title.");
          state.editingJobId = null;
          if (state.result && state.result.job_id === item.job_id) {
            state.result.title = updated.item.title;
            state.result.download_name = updated.item.download_name;
            $("reader-title").textContent = updated.item.title;
            $("top-download-mp3").download = updated.item.download_name;
            $("bar-download-mp3").download = updated.item.download_name;
          }
          showToast("History updated.");
          loadHistory();
        });
      }

      if (isDeleting) {
        card.querySelector(`[data-del-cancel="${item.job_id}"]`).addEventListener("click", () => {
          state.deletingJobId = null;
          loadHistory();
        });
        card.querySelector(`[data-del-confirm="${item.job_id}"]`).addEventListener("click", async () => {
          const r = await apiFetch(`/api/history/${item.job_id}`, { method: "DELETE" });
          if (!r.ok) return showToast("Could not delete item.");
          state.deletingJobId = null;
          if (state.result && state.result.job_id === item.job_id) {
            backToStudio();
          }
          showToast("Deleted from your library.");
          loadHistory();
        });
      }

      list.appendChild(card);
    }
  } catch {
    // ignore silently
  }
}

function openDrawer() {
  if (!state.user) return;
  state.editingJobId = null;
  state.deletingJobId = null;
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

  // Auth events (Login ID + Password)
  $("auth-tab-login").addEventListener("click", () => setAuthPanel("login"));
  $("auth-tab-register").addEventListener("click", () => setAuthPanel("register"));

  $("login-submit-btn").addEventListener("click", handleLogin);
  $("login-id-input").addEventListener("keydown", (e) => { if (e.key === "Enter") handleLogin(); });
  $("login-password-input").addEventListener("keydown", (e) => { if (e.key === "Enter") handleLogin(); });

  $("reg-submit-btn").addEventListener("click", handleRegister);
  $("reg-password-confirm").addEventListener("keydown", (e) => { if (e.key === "Enter") handleRegister(); });

  document.querySelectorAll(".pw-toggle").forEach((btn) => {
    btn.addEventListener("click", () => {
      const inp = $(btn.dataset.pwTarget);
      if (!inp) return;
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      btn.textContent = show ? "Hide" : "Show";
      btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
    });
  });

  $("logout-btn").addEventListener("click", handleLogout);
  $("user-pill-btn").addEventListener("click", openDrawer);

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
  $("load-sample-qa-btn").addEventListener("click", handleLoadSampleQa);
  $("reanalyze-btn").addEventListener("click", handleReanalyze);
  $("mode-separate-btn").addEventListener("click", () => setConvMode("separate"));
  $("mode-full-btn").addEventListener("click", () => setConvMode("full"));
  $("select-all-sections-btn").addEventListener("click", () => {
    if (!state.analysis) return;
    state.selectedSectionIds = new Set((state.analysis.sections || []).map((s) => s.id));
    renderSectionList("section-list", state.analysis.sections || []);
    renderSectionList("ignored-list", state.analysis.ignored_sections || []);
    updateSectionCountLabel();
    updateConvertButton();
  });
  $("clear-all-sections-btn").addEventListener("click", () => {
    if (!state.analysis) return;
    state.selectedSectionIds = new Set();
    renderSectionList("section-list", state.analysis.sections || []);
    renderSectionList("ignored-list", state.analysis.ignored_sections || []);
    updateSectionCountLabel();
    updateConvertButton();
  });
  $("prev-track-btn").addEventListener("click", () => {
    if (state.playlistIdx > 0) {
      state.playlistIdx -= 1;
      openReader(state.playlist[state.playlistIdx], state.playlist, state.zipUrl, true);
    }
  });
  $("next-track-btn").addEventListener("click", () => {
    if (state.playlistIdx < state.playlist.length - 1) {
      state.playlistIdx += 1;
      openReader(state.playlist[state.playlistIdx], state.playlist, state.zipUrl, true);
    }
  });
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

  document.querySelectorAll(".speed-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.speed = parseFloat(pill.dataset.speed);
      document.querySelectorAll(".speed-pill").forEach((p) => p.classList.toggle("active", p === pill));
    });
  });

  $("convert-btn").addEventListener("click", startConversion);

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

  // Audio player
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

  document.addEventListener("keydown", (e) => {
    if ($("reader-view").hidden) return;
    if (["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(document.activeElement?.tagName)) return;
    if (e.code === "Space") {
      e.preventDefault();
      if (audio.paused) audio.play().catch(() => {});
      else audio.pause();
    }
  });

  bootstrapAuth();
}

document.addEventListener("DOMContentLoaded", init);
