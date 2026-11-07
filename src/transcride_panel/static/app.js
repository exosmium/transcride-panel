// Transcride Panel front-end
(() => {
  const $ = (sel) => document.querySelector(sel);
  const dropCard = $("#drop-card");
  const dropInner = $("#drop-inner");
  const fileInput = $("#file-input");
  const jobsEl = $("#jobs");
  const jobsSection = $("#jobs-section");
  const historyEl = $("#history");
  const historySection = $("#history-section");
  const viewerSection = $("#viewer-section");
  const viewerFile = $("#viewer-file");
  const viewerActions = $("#viewer-actions");
  const viewerContent = $("#viewer-content");
  const viewerTabs = $("#viewer-tabs");
  const statusLine = $("#status-line");
  const serverInfo = $("#server-info");
  const toast = $("#toast");
  const modelSelect = $("#model-select");
  const modelDesc = $("#model-desc");

  let pollTimer = null;
  let currentJobId = null;
  let currentTab = "text";
  const activeJobs = new Map(); // id -> job (cached)
  const historyCache = [];

  // Model selection. Persisted in localStorage so the choice survives reloads.
  const MODEL_KEY = "tstudio.model";
  let models = [];        // [{id,label,tagline,device,available}]
  let defaultModel = "whisper";
  function selectedModel() {
    return localStorage.getItem(MODEL_KEY) || defaultModel || "whisper";
  }
  function setModelDesc() {
    const m = models.find((x) => x.id === modelSelect.value);
    if (modelDesc) modelDesc.textContent = m ? m.tagline : "";
  }
  function loadModels() {
    return api("/api/models").then((d) => {
      models = d.models || [];
      defaultModel = d.default || "whisper";
      // Populate the selector from the server (source of truth for labels).
      if (modelSelect) {
        modelSelect.innerHTML = models
          .map((m) =>
            `<option value="${esc(m.id)}"${
              !m.available ? " disabled" : ""
            }>${esc(m.label)}${m.available ? "" : " — unavailable"}</option>`
          )
          .join("");
        // Restore the persisted choice if it's still available; else default.
        const saved = selectedModel();
        const savedOk = models.find((m) => m.id === saved && m.available);
        modelSelect.value = savedOk ? savedOk.id : (defaultModel &&
          models.find((m) => m.id === defaultModel && m.available)
            ? defaultModel : models.find((m) => m.available)?.id);
        setModelDesc();
      }
    }).catch(() => {});
  }

  // ---------------- helpers ----------------
  function fmtDuration(s) {
    if (!s) return "—";
    s = Math.round(s);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    if (h) return `${h}h ${m}m`;
    if (m) return `${m}m ${sec}s`;
    return `${sec}s`;
  }
  // Realtime speed: how fast the audio is processed vs wall-clock.
  // e.g. "24x" means 24 seconds of audio transcribed per second of wall time.
  function fmtSpeed(elapsedSec, progress) {
    if (!elapsedSec || !progress || progress <= 0) return "";
    const x = (elapsedSec / progress) / elapsedSec; // audio-sec / wall-sec
    if (!isFinite(x) || x <= 0) return "";
    const v = x >= 100 ? Math.round(x) : Math.round(x * 10) / 10;
    return `${v}x`;
  }
  function fmtBytes(b) {
    if (!b) return "";
    const u = ["B", "KB", "MB", "GB"];
    let i = 0;
    while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return `${b.toFixed(b < 10 && i > 0 ? 1 : 0)} ${u[i]}`;
  }
  function esc(s) {
    return (s || "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  // Hugeicons (stroke, 24x24) — color inherits via currentColor.
  const ICONS = {
    download: (s = 16) =>
      `<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M16.9504 12.1817C17.1981 12.814 16.5076 13.5726 15.1267 15.0899C13.6702 16.6902 12.9201 17.4904 12 17.5C11.0799 17.4904 10.3298 16.6902 8.87331 15.0899C7.49239 13.5726 6.80193 12.814 7.04964 12.1817C7.05868 12.1586 7.06851 12.1359 7.0791 12.1135C7.34928 11.542 8.24477 11.5029 10 11.5002V4.99998C10 4.53501 10 4.30253 10.0511 4.11179C10.1898 3.59414 10.5941 3.1898 11.1118 3.05111C11.3025 3 11.535 3 12 3C12.4649 3 12.6974 3 12.8882 3.05111C13.4058 3.1898 13.8102 3.59414 13.9489 4.11179C14 4.30253 14 4.53501 14 4.99998V11.5002C15.7552 11.5029 16.6507 11.542 16.9209 12.1135C16.9315 12.1359 16.9413 12.1586 16.9504 12.1817Z" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/><path d="M5.00006 21H19.0001" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
    copy: (s = 16) =>
      `<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M11.502 13.0003L20.502 13.0003" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/><path d="M13.5019 10.0003C13.5019 10.0003 10.502 12.2097 10.502 13.0003C10.5019 13.7909 13.502 16.0003 13.502 16.0003" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/><path d="M13.998 2.00027H8.99805C8.16962 2.00027 7.49805 2.67185 7.49805 3.50027C7.49805 4.3287 8.16962 5.00027 8.99805 5.00027H13.998C14.8265 5.00027 15.498 4.3287 15.498 3.50027C15.498 2.67185 14.8265 2.00027 13.998 2.00027Z" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/><path d="M15.4981 3.50027C17.0515 3.54709 17.9781 3.72035 18.6194 4.36164C19.4466 5.18885 19.495 6.49068 19.4979 9.00027M7.49795 3.50027C5.94456 3.54708 5.01802 3.72034 4.37673 4.36163C3.49805 5.24031 3.49805 6.65453 3.49806 9.48296L3.49805 15.9998C3.49805 18.8282 3.49806 20.2424 4.37674 21.1211C5.25541 21.9997 6.66963 21.9997 9.49805 21.9997L13.498 21.9997C16.3265 21.9997 17.7407 21.9997 18.6194 21.1211C19.3877 20.3527 19.4842 19.175 19.4963 17.0003" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
    trash: (s = 16) =>
      `<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M19.5 5.5L18.8803 15.5251C18.7219 18.0864 18.6428 19.3671 18.0008 20.2879C17.6833 20.7431 17.2747 21.1273 16.8007 21.416C15.8421 22 14.559 22 11.9927 22C9.42312 22 8.1383 22 7.17905 21.4149C6.7048 21.1257 6.296 20.7408 5.97868 20.2848C5.33688 19.3626 5.25945 18.0801 5.10461 15.5152L4.5 5.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M3 5.5H21M16.0557 5.5L15.3731 4.09173C14.9196 3.15626 14.6928 2.68852 14.3017 2.39681C14.215 2.3321 14.1231 2.27454 14.027 2.2247C13.5939 2 13.0741 2 12.0345 2C10.9688 2 10.436 2 9.99568 2.23412C9.8981 2.28601 9.80498 2.3459 9.71729 2.41317C9.32164 2.7167 9.10063 3.20155 8.65861 4.17126L8.05292 5.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`,
    eye: (s = 16) =>
      `<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M2 8C2 8 6.47715 3 12 3C17.5228 3 22 8 22 8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M21.544 13.045C21.848 13.4713 22 13.6845 22 14C22 14.3155 21.848 14.5287 21.544 14.955C20.1779 16.8706 16.6892 21 12 21C7.31078 21 3.8221 16.8706 2.45604 14.955C2.15201 14.5287 2 14.3155 2 14C2 13.6845 2.15201 13.4713 2.45604 13.045C3.8221 11.1294 7.31078 7 12 7C16.6892 7 20.1779 11.1294 21.544 13.045Z" stroke="currentColor" stroke-width="1.5"/><path d="M15 14C15 12.3431 13.6569 11 12 11C10.3431 11 9 12.3431 9 14C9 15.6569 10.3431 17 12 17C13.6569 17 15 15.6569 15 14Z" stroke="currentColor" stroke-width="1.5"/></svg>`,
    time: (s = 16) =>
      `<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="1.5"/><path d="M9.5 9.5L12.9999 12.9996M16 8L11 13" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
    speed: (s = 16) =>
      `<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M13.5 13L17 9M14 15C14 16.1046 13.1046 17 12 17C10.8954 17 10 16.1046 10 15C10 13.8954 10.8954 13 12 13C13.1046 13 14 13.8954 14 15Z" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M6 12C6 8.68629 8.68629 6 12 6C13.0929 6 14.1175 6.29218 15 6.80269" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M2.50006 12.0001C2.50006 7.52172 2.50006 5.28255 3.8913 3.8913C5.28255 2.50006 7.52172 2.50006 12.0001 2.50006C16.4784 2.50006 18.7176 2.50006 20.1088 3.8913C21.5001 5.28255 21.5001 7.52172 21.5001 12.0001C21.5001 16.4784 21.5001 18.7176 20.1088 20.1088C18.7176 21.5001 16.4784 21.5001 12.0001 21.5001C7.52172 21.5001 5.28255 21.5001 3.8913 20.1088C2.50006 18.7176 2.50006 16.4784 2.50006 12.0001Z" stroke="currentColor" stroke-width="1.5"/></svg>`,
  };
  // Resolve a model's short display label from its id (falls back to the raw
  // id). Used to tag job rows with which engine produced them.
  function modelName(job) {
    // Jobs store either a full label (model) or an id (model_id).
    if (job.model) return job.model;
    const m = models.find((x) => x.id === job.model_id);
    return m ? m.label : (job.model_id || "");
  }
  function showToast(msg, ms = 3200) {
    toast.textContent = msg;
    toast.hidden = false;
    toast.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => {
      toast.hidden = true;
      toast.classList.remove("show");
    }, ms);
  }

  // ---------------- API ----------------
  async function api(path, opts = {}) {
    const res = await fetch(path, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  // ---------------- health ----------------
  async function refreshHealth() {
    try {
      const h = await api("/api/health");
      statusLine.innerHTML = `<span class="dot"></span> ${h.status === "busy" ? "transcribing…" : "ready"}`;
      statusLine.className = `status ${h.status}`;
      serverInfo.innerHTML = `<div>${esc(h.model)}</div><div>device: ${esc(h.device)}</div>`;
    } catch (e) {
      statusLine.innerHTML = `<span class="dot"></span> offline`;
      statusLine.className = "status";
      serverInfo.textContent = "server unreachable";
    }
  }

  // ---------------- upload + transcribe ----------------
  async function handleFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    for (const f of files) {
      try {
        const fd = new FormData();
        fd.append("file", f);
        const up = await api("/api/upload", { method: "POST", body: fd });
        const tr = await api("/api/transcribe", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ file_id: up.file_id, lang: null, model: selectedModel() }),
        });
        activeJobs.set(tr.job_id, {
          id: tr.job_id, filename: f.name, status: "queued", progress: 0,
          stage: "queued", model_id: selectedModel(),
        });
        showToast(`Queued ${f.name}`);
      } catch (e) {
        showToast(`Failed: ${e.message}`, 5000);
      }
    }
    fileInput.value = "";
    renderJobs();
    startPolling();
  }

  // ---------------- polling ----------------
  // Poll active jobs every 400ms from the live job endpoint (freshest progress
  // + eta). Each poll glides the bar (CSS width transition over 380ms) so the
  // fill never jumps. History/health refresh on a slower cadence.
  const POLL_MS = 400;
  let healthTick = 0;
  function startPolling() {
    if (pollTimer) return;
    pollTimer = setInterval(pollOnce, POLL_MS);
    pollOnce();
  }
  async function pollOnce() {
    if (!activeJobs.size) {
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      return;
    }
    // Fetch every active job's live progress concurrently (lightweight endpoint).
    const ids = [...activeJobs.keys()];
    const results = await Promise.allSettled(
      ids.map((id) => api(`/api/job/${id}/progress`))
    );
    let changed = false;
    for (let i = 0; i < ids.length; i++) {
      const r = results[i];
      if (r.status !== "fulfilled") continue;
      const j = r.value;
      const prev = activeJobs.get(ids[i]);
      if (!prev) continue;
      activeJobs.set(ids[i], { ...prev, ...j });
      updateJobProgress(j);
      changed = true;
      if (j.status === "done") {
        activeJobs.delete(ids[i]);
        showToast(`Finished: ${j.name || j.filename}`);
        renderJobs();
        refreshHistory().then(renderHistory);
      } else if (j.status === "error") {
        activeJobs.delete(ids[i]);
        showToast(`Error: ${j.error || "failed"}`, 5000);
        renderJobs();
      } else if (j.status === "cancelled") {
        activeJobs.delete(ids[i]);
        showToast("Cancelled");
        renderJobs();
      } else if (j.status === "cancelling") {
        // Still winding down: keep it in activeJobs and show the cancelling state.
        const refs = barRefs.get(ids[i]);
        if (refs) {
          refs.bar.style.width = (j.progress || 0) * 100 + "%";
          refs.left.textContent = "Cancelling…";
          refs.right.textContent = "stopping";
        }
      }
    }
    // Health on a slower cadence (~every 5 polls).
    if (++healthTick % 5 === 0) refreshHealth();
  }

  // Rebuild the active set from history (used at boot / after upload).
  async function refreshJobs() {
    const { jobs } = await api("/api/history").catch(() => ({ jobs: [] }));
    for (const j of jobs) {
      if (j.status === "running" || j.status === "queued") {
        activeJobs.set(j.id, j);
      }
    }
    // remove any active that finished
    const liveIds = new Set(jobs.map((j) => j.id));
    for (const id of [...activeJobs.keys()]) {
      const job = jobs.find((j) => j.id === id);
      if (job && job.status === "done") {
        activeJobs.delete(id);
        showToast(`Finished: ${job.filename}`);
      } else if (job && job.status === "error") {
        activeJobs.delete(id);
        showToast(`Error: ${job.error || "failed"}`, 5000);
      } else if (!liveIds.has(id)) {
        activeJobs.delete(id);
      }
    }
    return activeJobs.size;
  }

  async function refreshHistory() {
    const { jobs } = await api("/api/history").catch(() => ({ jobs: [] }));
    historyCache.length = 0;
    for (const j of jobs) {
      if (j.status === "done") historyCache.push(j);
    }
  }

  // ---------------- rendering ----------------
  // Live progress-bar refs so we can update width + labels between full re-renders
  // without rebuilding the DOM (keeps the bar gliding instead of rebuilding each poll).
  const barRefs = new Map(); // jobId -> {bar, left, right}
  function renderJobs() {
    if (!activeJobs.size) {
      jobsSection.hidden = true;
      barRefs.clear();
      return;
    }
    jobsSection.hidden = false;
    jobsEl.innerHTML = "";
    barRefs.clear();
    for (const job of [...activeJobs.values()].sort((a, b) => (a.created || "").localeCompare(b.created || ""))) {
      const el = document.createElement("div");
      el.className = "job";
      if (job.status === "running") {
        const pct = Math.round((job.progress || 0) * 100);
        const m = modelName(job);
        el.innerHTML = `
          <div class="job-progress">
            <div class="job-name">${esc(job.name || job.filename)}${
              m ? `<span class="job-model">${esc(m)}</span>` : ""
            }</div>
            <div class="progress"><i style="width:${pct}%"></i></div>
            <div class="job-progressrow">
              <span class="job-left">Progress ${pct}%</span>
              <span class="job-right"></span>
            </div>
          </div>
          <div class="job-actions">
            <button class="icon-btn danger" data-cancel="${job.id}" title="Cancel" aria-label="Cancel">${ICONS.trash(18)}</button>
          </div>`;
        barRefs.set(job.id, {
          bar: el.querySelector(".progress > i"),
          left: el.querySelector(".job-left"),
          right: el.querySelector(".job-right"),
        });
      } else {
        el.innerHTML = `
          <span class="status-dot queued"></span>
          <div class="job-name">${esc(job.name || job.filename)}</div>
          <div class="job-actions">
            <button class="icon-btn danger" data-cancel="${job.id}" title="Cancel" aria-label="Cancel">${ICONS.trash(18)}</button>
          </div>`;
      }
      jobsEl.appendChild(el);
    }
    jobsEl.querySelectorAll("[data-cancel]").forEach((b) =>
      b.onclick = async () => {
        try { await api(`/api/cancel/${b.dataset.cancel}`, { method: "POST" }); showToast("Cancel requested"); }
        catch (e) { showToast(e.message); }
      });
  }
  // Lightweight per-job update: glides the bar + refreshes labels without a full re-render.
  function updateJobProgress(job) {
    const refs = barRefs.get(job.id);
    if (!refs) return;
    const pct = Math.round((job.progress || 0) * 100);
    refs.bar.style.width = pct + "%";
    if (job.status === "cancelling") {
      refs.left.textContent = "Cancelling…";
      refs.right.textContent = "stopping";
      return;
    }
    refs.left.textContent = `Progress ${pct}%`;
    const etaSec = job.eta ? job.eta : 0;
    refs.right.textContent = job.status === "running"
      ? (etaSec > 0 ? `${fmtDuration(etaSec)} left` : "calculating…")
      : "queued";
  }

  function renderHistory() {
    if (!historyCache.length) {
      historySection.hidden = true;
      return;
    }
    historySection.hidden = false;
    historyEl.innerHTML = "";
    for (const j of historyCache) {
      const el = document.createElement("div");
      el.className = "job";
      const dot = `<span class="status-dot ${j.status}"></span>`;
      const m = modelName(j);
      el.innerHTML = `
        ${dot}
        <div class="job-name">${esc(j.name || j.filename)}${m ? `<span class="job-model">${esc(m)}</span>` : ""}${j.duration ? ` <span class="job-dur">${fmtDuration(j.duration)}</span>` : ""}</div>
        <div class="job-actions">
          <button class="icon-btn" data-view="${j.id}" title="View" aria-label="View">${ICONS.eye(18)}</button>
          <button class="icon-btn danger" data-del="${j.id}" title="Delete" aria-label="Delete">${ICONS.trash(18)}</button>
        </div>`;
      historyEl.appendChild(el);
    }
    historyEl.querySelectorAll("[data-view]").forEach((b) => (b.onclick = () => openViewer(b.dataset.view)));
    historyEl.querySelectorAll("[data-del]").forEach((b) =>
      (b.onclick = async () => {
        if (!confirm("Delete this transcription and its files?")) return;
        try { await api(`/api/job/${b.dataset.del}`, { method: "DELETE" }); showToast("Deleted"); refreshHistory(); renderHistory(); }
        catch (e) { showToast(e.message); }
      }));
  }

  // ---------------- viewer ----------------
  async function openViewer(jobId) {
    currentJobId = jobId;
    currentTab = "text";
    viewerSection.hidden = false;
    jobsSection.hidden = true;
    historySection.hidden = true;
    viewerContent.textContent = "Loading…";
    setTab("text");
    try {
      const job = await api(`/api/job/${jobId}`);
      viewerFile.textContent = job.filename;
      renderViewerActions(job);
      renderTabContent(job);
    } catch (e) {
      viewerContent.textContent = "Failed to load: " + e.message;
    }
    viewerSection.scrollIntoView({ behavior: "smooth" });
  }

  function renderViewerActions(job) {
    viewerActions.innerHTML = "";
    const outs = job.outputs || {};
    const names = ["txt", "srt", "vtt", "json"];
    for (const n of names) {
      if (outs[n]) {
        const b = document.createElement("a");
        b.className = "btn";
        b.innerHTML = ICONS.download(16) + ` <span>${esc(n)}</span>`;
        b.href = `/files/${job.id}/${outs[n]}`;
        b.download = outs[n];
        viewerActions.appendChild(b);
      }
    }
    const copy = document.createElement("button");
    copy.className = "btn";
    copy.innerHTML = ICONS.copy(16) + " Copy";
    copy.onclick = () => {
      navigator.clipboard.writeText(viewerContent.textContent).then(
        () => showToast("Copied to clipboard"), () => showToast("Copy failed"));
    };
    viewerActions.appendChild(copy);
  }

  function renderTabContent(job) {
    if (currentTab === "text") {
      viewerContent.textContent = job.text || "";
    } else {
      const outs = job.outputs || {};
      if (!outs[currentTab]) {
        viewerContent.textContent = "No " + currentTab + " output";
        return;
      }
      fetch(`/files/${job.id}/${outs[currentTab]}`).then((r) => r.text()).then((t) => {
        if (currentTab === (job.outputs ? "x" : "")) return;
        viewerContent.textContent = t;
      });
    }
  }

  function setTab(tab) {
    currentTab = tab;
    viewerTabs.querySelectorAll("button").forEach((b) =>
      b.classList.toggle("active", b.dataset.tab === tab));
    if (currentJobId) {
      api(`/api/job/${currentJobId}`).then(renderTabContent).catch(() => {});
    }
  }

  viewerTabs.querySelectorAll("button").forEach((b) => (b.onclick = () => setTab(b.dataset.tab)));
  $("#back-btn").onclick = () => {
    viewerSection.hidden = true;
    jobsSection.hidden = !activeJobs.size;
    historySection.hidden = !historyCache.length;
  };

  // ---------------- drag & drop ----------------
  ["dragenter", "dragover"].forEach((ev) =>
    dropCard.addEventListener(ev, (e) => { e.preventDefault(); dropCard.classList.add("dragover"); }));
  ["dragleave", "drop"].forEach((ev) =>
    dropCard.addEventListener(ev, (e) => { e.preventDefault(); dropCard.classList.remove("dragover"); }));
  dropCard.addEventListener("drop", (e) => handleFiles(e.dataTransfer.files));
  dropInner.addEventListener("click", (e) => {
    if (e.target.tagName === "LABEL" || e.target.tagName === "INPUT") return;
    fileInput.click();
  });
  fileInput.addEventListener("change", () => handleFiles(fileInput.files));

  // paste
  window.addEventListener("paste", (e) => {
    const files = e.clipboardData?.files;
    if (files && files.length) handleFiles(files);
  });

  // Model selector: persist the choice + update the description line.
  if (modelSelect) {
    modelSelect.addEventListener("change", () => {
      localStorage.setItem(MODEL_KEY, modelSelect.value);
      setModelDesc();
    });
  }

  // ---------------- boot ----------------
  loadModels();
  refreshHealth();
  refreshJobs().then((n) => {
    renderJobs();
    // If the server already has running/queued jobs (e.g. started via API, or
    // the page was reloaded mid-job), keep polling so they stay visible.
    if (n > 0) startPolling();
  });
  refreshHistory().then(renderHistory);
  setInterval(refreshHealth, 4000);
})();
