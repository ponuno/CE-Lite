/* CELite Studio UI — vanilla JS, local only. */
"use strict";

const tokenMeta = document.querySelector('meta[name="studio-token"]');
const S = {
  token: tokenMeta ? tokenMeta.content : "",
  project: null,
  run: null,
  candidates: [],
  exports: [],
  selectedCandidate: null,
  selectedExport: null,
  events: [],
  stream: null,
  tab: "overview",
  mode: "shaded",
  desktop: { enabled: false },
  projects: [],
  connections: [],
  providers: [],
  agentRun: null,
  agentEvents: [],
  agentStream: null,
  catalog: null,
  selectedAssets: new Set(),
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[ch]));

const num = (value) => {
  const n = Number(value ?? 0);
  return Number.isFinite(n) ? n.toLocaleString("ru-RU") : String(value ?? "");
};

const bytes = (value) => {
  const n = Number(value ?? 0);
  if (!Number.isFinite(n) || n <= 0) return "0 B";
  if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(2) + " MiB";
  if (n >= 1024) return (n / 1024).toFixed(1) + " KiB";
  return n + " B";
};

const pct = (value) => {
  const n = Number(value ?? 0);
  return (Number.isFinite(n) ? n * 100 : 0).toFixed(1) + "%";
};

const short = (value, size = 12) => {
  const text = String(value || "");
  return text ? text.slice(0, size) : "—";
};

const cls = (status) => {
  const s = String(status || "").toLowerCase();
  if (["passed", "completed", "ready", "approved", "approved_by_policy"].includes(s)) return "good";
  if (["failed", "cancelled", "rejected", "not_checked"].includes(s)) return "bad";
  if (["running", "queued", "pending", "paused", "below_policy", "interrupted"].includes(s)) return "warn";
  return "info";
};

const pill = (text, status) => `<span class="pill ${cls(status)}">${esc(text)}</span>`;
const artifactUrl = (id) => `/api/v1/artifacts/${encodeURIComponent(id)}`;

const stateRu = {
  queued: "queued", running: "running", paused: "paused",
  completed: "completed", failed: "failed", cancelled: "cancelled",
  interrupted: "interrupted", ready: "ready", pending: "pending review",
  approved: "approved", rejected: "rejected", below_policy: "below policy",
  passed: "passed", not_checked: "not checked",
};

async function api(path, options = {}) {
  const opts = { ...options };
  opts.headers = { ...(opts.headers || {}) };
  if (S.token) opts.headers["X-Studio-Token"] = S.token;
  if (opts.body && typeof opts.body !== "string") {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const response = await fetch(path, opts);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const payload = await response.json();
      detail = payload.message || payload.detail || detail;
    } catch (_) { /* not JSON */ }
    throw new Error(`${response.status}: ${detail}`);
  }
  if (response.status === 204) return null;
  return response.json();
}

function setError(message) {
  const banner = $("#error-banner");
  if (!message) {
    banner.classList.add("hidden");
    banner.textContent = "";
    return;
  }
  banner.textContent = message;
  banner.classList.remove("hidden");
}

function notice(message, kind = "info") {
  const el = $("#notice");
  if (!message) { el.classList.add("hidden"); el.textContent = ""; return; }
  el.className = `banner ${kind}`;
  el.textContent = message;
}

function showTab(name) {
  S.tab = name;
  $$("#tabs .tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === name));
  $$("#main > section.panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${name}`);
  });
  render();
}

function chip(label, status) {
  return `<span class="chip ${cls(status)}">${esc(label)}</span>`;
}

/* ---------------------------------------------------------------- boot */
async function boot() {
  try {
    const session = await api("/api/v1/session");
    S.desktop = session.desktop || { enabled: false };
    S.projects = session.projects || [];
    try {
      S.providers = (await api("/api/v1/providers/catalog")).providers || [];
    } catch (_) { S.providers = []; }
    if (S.projects.length) S.project = S.projects[0];
    renderProjectList();
    if (S.desktop.enabled) {
      $("#open-logs").classList.remove("hidden");
      if (S.desktop.default_project_root && !$("#setup-root").value) {
        $("#setup-root").value = S.desktop.default_project_root;
      }
      const recent = S.desktop.recent_projects || [];
      const select = $("#recent-projects");
      if (select) {
        select.innerHTML = `<option value="">—</option>` +
          recent.map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
      }
    }
    $("#new-project").classList.remove("hidden");
    await refresh();
  } catch (err) {
    setError(err.message);
  }
}

function renderProjectList() {
  const select = $("#project-select");
  if (!select) return;
  select.classList.toggle("hidden", !S.projects.length);
  select.innerHTML = S.projects.map((p) =>
    `<option value="${esc(p.id)}" ${S.project && p.id === S.project.id ? "selected" : ""}>${esc(p.name || p.id)}</option>`).join("");
}

async function refresh() {
  setError("");
  if (!S.project) {
    showSetup(true);
    render();
    return;
  }
  try {
    S.project = await api(`/api/v1/projects/${S.project.id}`);
    try {
      S.projects = (await api("/api/v1/projects")).projects;
    } catch (_) { /* keep the last known list */ }
    const runs = await api(`/api/v1/projects/${S.project.id}/runs?limit=20`);
    // Export/verify runs are bookkeeping; the asset view follows the latest
    // optimization run so its candidates stay on screen after an export.
    S.run = runs.runs.find((item) =>
      item.kind === "single_asset" || item.kind === "asset_pack")
      || runs.runs[0] || null;
    if (S.run) {
      S.run = await api(`/api/v1/runs/${S.run.id}`);
      S.candidates = S.run.candidates;
      if (!S.selectedCandidate && S.candidates.length) S.selectedCandidate = S.candidates[0].id;
    } else {
      S.candidates = [];
    }
    const exports = await api(`/api/v1/projects/${S.project.id}/exports?limit=20`);
    S.exports = exports.exports;
    if (!S.selectedExport && S.exports.length) S.selectedExport = S.exports[0].id;
    try {
      S.connections = (await api(
        `/api/v1/projects/${S.project.id}/connections`)).connections || [];
    } catch (_) { S.connections = []; }
    if (S.project.kind === "asset_pack") {
      try {
        S.catalog = await api(
          `/api/v1/projects/${S.project.id}/catalog?limit=100`);
      } catch (_) { S.catalog = null; }
    } else {
      S.catalog = null;
    }
    try {
      const agentRuns = await api(
        `/api/v1/projects/${S.project.id}/agent-runs?limit=20`);
      const latest = (agentRuns.agent_runs || []).find(
        (item) => !item.pack_agent_run_id) || null;
      if (latest && (!S.agentRun || S.agentRun.id !== latest.id)) {
        S.agentRun = latest;
        S.agentEvents = [];
      } else if (latest) {
        S.agentRun = await api(`/api/v1/agent-runs/${latest.id}`);
      }
    } catch (_) { /* no agent runs yet */ }
    showSetup(false);
    render();
    if (S.run && ["queued", "running", "paused"].includes(S.run.state)) openStream(S.run.id);
    if (S.agentRun && ["planning", "running", "waiting_tool", "reviewing",
                       "paused"].includes(S.agentRun.state)) openAgentStream(S.agentRun.id);
  } catch (err) {
    setError(err.message);
  }
}

function showSetup(visible) {
  $("#setup").classList.toggle("hidden", !visible);
  $("#setup").classList.toggle("active", visible);
  $$("#tabs .tab").forEach((btn) => { btn.disabled = visible; });
  $("#tab-overview").classList.toggle("active", !visible && S.tab === "overview");
}

/* ---------------------------------------------------------------- run */
async function startRun() {
  if (!S.project) return;
  const ratios = $("#ratios").value.split(",").map((v) => Number(v.trim())).filter((v) => v > 0);
  const scales = $("#scales").value.split(",").map((v) => Number(v.trim())).filter((v) => v > 0);
  const useAi = Boolean($("#use-ai") && $("#use-ai").checked);
  const consent = Boolean($("#ai-consent") && $("#ai-consent").checked);
  const provider = S.project.provider || { id: "none" };
  const model = $("#ai-model") ? $("#ai-model").value.trim() : "";
  const isPack = S.project.kind === "asset_pack";
  if (useAi && isPack) {
    setError("AI advisory for a whole asset pack is not implemented yet.");
    return;
  }
  if (useAi && !consent) {
    setError("Explicit consent is required before sending candidate evidence to a provider.");
    return;
  }
  try {
    notice("Analysing and building candidates…");
    const requestedSize = Number($("#preview-size") ? $("#preview-size").value : 384);
    // Keep the UI bounds identical to runs.create(): 128..1024 pixels.
    const size = Math.max(128, Math.min(1024,
      Number.isFinite(requestedSize) ? Math.round(requestedSize) : 384));
    const body = {
      ratios, weight_scales: scales, profile: S.project.profile, size,
      limit: $("#pack-limit") ? Number($("#pack-limit").value) : 8,
    };
    if (useAi) {
      body.ai = { enabled: true, consent: true,
                  provider: provider.id, model };
    }
    const result = await api(`/api/v1/projects/${S.project.id}/runs`, {
      method: "POST",
      headers: { "Idempotency-Key": `ui-${Date.now()}` },
      body,
    });
    S.run = result.run;
    S.selectedCandidate = null;
    S.events = [];
    showTab("live");
    openStream(S.run.id);
    await refresh();
  } catch (err) {
    setError(err.message);
  }
}

function openStream(runId) {
  if (S.stream) S.stream.close();
  if (!runId) return;
  const stream = new EventSource(`/api/v1/runs/${runId}/events?after=0`);
  S.stream = stream;
  stream.onmessage = (event) => pushEvent(event, "message");
  const types = ["task_started", "task_completed", "task_failed", "task_cancelled",
    "progress", "candidate_built", "review_required", "run_started", "run_paused",
    "run_resumed", "run_completed", "run_interrupted", "run_cancelled",
    "export_ready", "export_verified", "snapshot", "agent_summary",
    "agent_unavailable", "proposal_created"];
  types.forEach((type) => stream.addEventListener(type, (event) => pushEvent(event, type)));
  stream.addEventListener("stream_end", () => stream.close());
  stream.onerror = () => {
    // EventSource reconnects itself.  The journal is durable and idempotent.
  };
}

function pushEvent(event, type) {
  let payload = {};
  try { payload = JSON.parse(event.data); } catch (_) { /* ignore */ }
  S.events.push({ id: Number(event.lastEventId || 0), type, payload });
  if (S.events.length > 400) S.events.shift();
  if (type === "snapshot") {
    S.run = payload;
    S.candidates = payload.candidates || [];
    render();
    return;
  }
  if (["candidate_built", "review_required", "run_completed", "task_completed",
       "task_failed", "run_interrupted", "agent_summary", "agent_unavailable",
       "proposal_created"].includes(type)) {
    if (type === "run_completed") notice("");
    refreshRun();
  } else {
    renderLive();
  }
}

async function refreshRun() {
  if (!S.run) return;
  try {
    S.run = await api(`/api/v1/runs/${S.run.id}`);
    S.candidates = S.run.candidates;
    if (!S.selectedCandidate && S.candidates.length) S.selectedCandidate = S.candidates[0].id;
    render();
  } catch (err) {
    setError(err.message);
  }
}

async function runAction(action) {
  if (!S.run) return;
  try {
    S.run = await api(`/api/v1/runs/${S.run.id}/${action}`, { method: "POST", body: {} });
    render();
    if (action === "resume") openStream(S.run.id);
  } catch (err) {
    setError(err.message);
  }
}

/* ---------------------------------------------------------------- render */
function render() {
  renderProjectList();
  $("#project-chip").textContent = S.project
    ? `${S.project.name} · ${S.project.source.basename}`
    : "no project open";
  const chips = $("#status-chips");
  chips.innerHTML = [
    S.project ? chip(S.project.target.name, "info") : "",
    S.project ? chip(S.project.policy.name, "info") : "",
    S.run ? chip(stateRu[S.run.state] || S.run.state, S.run.state) : "",
  ].join("");
  $("#footer-meta").textContent = S.project
    ? `project ${short(S.project.id)} · schema ${S.project.schema_version}`
    : "";
  renderOverview();
  renderLive();
  renderAgent();
  renderCompare();
  renderBuild();
  renderSettings();
}

function renderOverview() {
  const el = $("#tab-overview");
  if (!S.project) { el.innerHTML = ""; return; }
  const snapshot = S.project.snapshot || {};
  const source = S.project.source || {};
  const warnings = (snapshot.warnings || []).concat(snapshot.blocking || []);
  const runMetrics = S.run ? aggregateMetrics(S.candidates) : null;
  const provider = S.project.provider || { id: "none" };
  const isPack = S.project.kind === "asset_pack";
  const aiReady = !isPack && provider.id === "openai"
    && Boolean(provider.model) && Boolean(provider.configured);
  el.innerHTML = `
    <div class="grid two">
      <article class="card">
        <h2>Source</h2>
        <table class="kv">
          <tr><th>File</th><td>${esc(source.basename)}</td></tr>
          <tr><th>Mode</th><td>${isPack ? "asset pack (file layer)" : "single asset"}</td></tr>
          ${isPack ? `<tr><th>Winning NIFs</th><td>${num((snapshot.counts || {}).by_kind ? (snapshot.counts.by_kind.model || 0) : (snapshot.files || []).length)}</td></tr>
          <tr><th>Layers</th><td>${num((snapshot.layers || []).length)}</td></tr>
          <tr><th>Shadowed</th><td>${num((snapshot.counts || {}).shadowed)}</td></tr>` :
          `<tr><th>Size</th><td>${bytes(source.size)}</td></tr>
          <tr><th>SHA-256</th><td class="mono">${esc(short(source.sha256, 20))}</td></tr>`}
          <tr><th>Profile</th><td>${esc(S.project.profile)}</td></tr>
          <tr><th>Support</th><td>${snapshot.supported ? pill("supported", "passed") : pill("unsupported", "failed")}</td></tr>
        </table>
        ${warnings.length ? `<div class="list warn-list">${warnings.map((w) => `<div>${esc(w)}</div>`).join("")}</div>` : `<p class="muted">No compatibility warnings.</p>`}
      </article>
      <article class="card">
        <h2>Run</h2>
        <p class="muted">The source is analysed, then real candidates are built with identical cameras. Source files are never modified.</p>
        <div class="form-row">
          <label>Ratios <input id="ratios" value="0.6,0.5,0.4"></label>
          <label>Weight scales <input id="scales" value="1.0"></label>
          <label>Preview size <input id="preview-size" type="number" value="384" min="128" max="1024"></label>
          ${isPack ? `<label>Batch limit <input id="pack-limit" type="number" value="8" min="1" max="32"></label>` : ""}
        </div>
        <div class="ai-box">
          <label class="inline"><input id="use-ai" type="checkbox" ${aiReady ? "" : "disabled"}>
            AI advisory</label>
          <label>Model <input id="ai-model" value="${esc(provider.model || "")}" ${aiReady ? "" : "disabled"}></label>
          <label class="inline"><input id="ai-consent" type="checkbox" ${aiReady ? "" : "disabled"}>
            I consent to sending candidate labels and numeric metrics to the provider</label>
          <p class="muted small">${isPack
            ? "AI advisory for a whole asset pack is not implemented yet; deterministic batch only."
            : aiReady
              ? "The provider cannot approve, export or modify files. Images are not sent."
              : "Configure an OpenAI model and API key in Settings to enable advisories."}</p>
        </div>
        <button id="start-run" class="btn primary">Analyse and optimise</button>
        ${S.run ? `<div class="run-line">${pill(stateRu[S.run.state] || S.run.state, S.run.state)}
          <span class="muted">${esc(S.run.id)}</span></div>` : ""}
      </article>
    </div>
    <div class="grid three">
      <article class="card stat"><span>Candidates</span><strong>${S.candidates.length}</strong><small>maximum 4 per asset</small></article>
      <article class="card stat"><span>Triangles</span><strong>${runMetrics ? num(runMetrics.before) + " → " + num(runMetrics.after) : "—"}</strong><small>${runMetrics ? pct(runMetrics.reduction) + " less" : "not run yet"}</small></article>
      <article class="card stat"><span>Checks</span><strong>${S.candidates.length ? S.candidates.filter((c) => c.validation.status === "passed").length + "/" + S.candidates.length : "—"}</strong><small>offline + reimport</small></article>
      <article class="card stat"><span>AI usage</span><strong>${S.run && S.run.usage ? num(S.run.usage.requests) : "—"}</strong><small>${S.run && S.run.usage ? num(S.run.usage.total_tokens) + " tokens · cost unknown" : "advisory only"}</small></article>
    </div>
    ${S.run ? renderTaskTable(S.run.tasks) : ""}
    ${renderRunChart()}
  `;
  const button = $("#start-run");
  if (button) button.onclick = startRun;
}

function aggregateMetrics(candidates) {
  if (!candidates.length) return null;
  const c = candidates[0];
  return {
    before: c.metrics.triangles_before,
    after: c.metrics.triangles_after,
    reduction: c.metrics.triangle_reduction,
  };
}

function renderTaskTable(tasks) {
  if (!tasks.length) return "";
  return `<article class="card"><h2>Tasks</h2><table class="data">
    <thead><tr><th>Step</th><th>State</th><th>Attempts</th><th>Message</th></tr></thead>
    <tbody>${tasks.map((t) => `<tr>
      <td>${esc(t.kind)}</td>
      <td>${pill(stateRu[t.state] || t.state, t.state)}</td>
      <td>${num(t.attempts)}</td>
      <td>${esc(t.error || t.message || "")}</td>
    </tr>`).join("")}</tbody></table></article>`;
}

function renderRunChart() {
  if (!S.events.length) return "";
  return `<article class="card"><h2>Run events</h2>
    <div class="event-mini">${S.events.slice(-12).map((e) =>
      `<div><span class="mono">#${e.id}</span> ${pill(e.type, e.type)}</div>`).join("")}</div>
  </article>`;
}

function renderLive() {
  const el = $("#tab-live");
  if (!S.run) {
    el.innerHTML = `<article class="card"><h2>Live</h2><p class="muted">Start an analysis on the Overview tab.</p></article>`;
    return;
  }
  const active = S.run.tasks.filter((t) => t.state === "running");
  el.innerHTML = `
    <div class="live-head">
      <div>
        <h2>${esc(stateRu[S.run.state] || S.run.state)}</h2>
        <p class="muted">${esc(S.run.kind)} · ${esc(S.run.id)}</p>
      </div>
      <div class="actions">
        <button class="btn ghost" data-run="pause" ${S.run.state === "running" ? "" : "disabled"}>Pause</button>
        <button class="btn ghost" data-run="resume" ${S.run.state === "paused" ? "" : "disabled"}>Resume</button>
        <button class="btn danger" data-run="cancel" ${["completed", "failed", "cancelled"].includes(S.run.state) ? "disabled" : ""}>Cancel</button>
      </div>
    </div>
    <div class="grid two">
      <article class="card">
        <h2>Current work</h2>
        ${active.length ? active.map((t) => `<div class="progress"><span>${esc(t.kind)}</span>
          <div class="bar"><i style="width:${Math.round((t.progress || 0) * 100)}%"></i></div>
          <small>${esc(t.message || "")}</small></div>`).join("") : `<p class="muted">No active tasks.</p>`}
        ${renderTaskTable(S.run.tasks)}
      </article>
      <article class="card">
        <h2>Log</h2>
        <div class="log-lines" id="live-log">${S.events.slice(-80).map((e) => `
          <div class="log-line"><span class="mono">#${e.id}</span>
          <span class="log-type">${esc(e.type)}</span>
          <span>${esc(eventText(e))}</span></div>`).join("") || `<p class="muted">Waiting for events…</p>`}</div>
        <p class="muted small">Only real tool events and completed artifacts are shown.</p>
      </article>
    </div>`;
  $$("#tab-live [data-run]").forEach((btn) => {
    btn.onclick = () => runAction(btn.dataset.run);
  });
}

function eventText(event) {
  const p = event.payload || {};
  if (p.label) return `${p.label}${p.status ? " · " + p.status : ""}`;
  if (p.kind) return p.kind;
  if (p.error) return p.error;
  if (p.state) return p.state;
  if (p.reason) return p.reason;
  if (event.type === "progress") return `stage ${p.stage || ""} ${p.index || ""}/${p.total || ""}`;
  return "";
}

function renderCompare() {
  const el = $("#tab-compare");
  if (!S.run || !S.candidates.length) {
    el.innerHTML = `<article class="card"><h2>Comparison</h2><p class="muted">No candidates yet.</p></article>`;
    return;
  }
  const candidate = S.candidates.find((c) => c.id === S.selectedCandidate) || S.candidates[0];
  S.selectedCandidate = candidate.id;
  const view = "three_quarter";
  const baselineId = (S.run.baseline || {})[`${view}/shaded`];
  const afterId = candidate.artifacts[`${candidate.label}/${view}/${S.mode}`]
    || candidate.artifacts[`${candidate.label}/${view}/shaded`];
  const assetPrefix = candidate.label.includes("/")
    ? candidate.label.slice(0, candidate.label.lastIndexOf("/") + 1) : "";
  const beforeWire = (S.run.baseline || {})[`${view}/wireframe`]
    || candidate.artifacts[`${assetPrefix}source_${view}/wireframe`];
  const beforeId = S.mode === "wireframe" ? beforeWire
    : (baselineId || candidate.artifacts[`${assetPrefix}source_${view}/shaded`]);
  const v = candidate.validation || {};
  const m = candidate.metrics || {};
  const proposal = (S.run.proposals || []).slice(-1)[0] || null;
  const proposalCandidate = proposal && proposal.candidate_id;
  el.innerHTML = `
    <div class="candidate-strip">${S.candidates.map((c) => `
      <button class="candidate-chip ${c.id === candidate.id ? "active" : ""}" data-cand="${c.id}">
        <span>${esc(c.label)}</span>${pill(stateRu[c.status] || c.status, c.status)}
        <small>${pct(c.metrics.triangle_reduction)} less</small>
      </button>`).join("")}</div>
    <div class="grid two">
      <article class="card">
        <div class="compare-head">
          <h2>Before / after</h2>
          <div class="seg">
            <button class="btn small ${S.mode === "shaded" ? "primary" : "ghost"}" data-mode="shaded">shaded</button>
            <button class="btn small ${S.mode === "wireframe" ? "primary" : "ghost"}" data-mode="wireframe">wireframe</button>
          </div>
        </div>
        ${beforeId && afterId ? `
        <div class="compare-frame" id="compare-frame">
          <img src="${artifactUrl(beforeId)}" alt="before" draggable="false">
          <img id="after-image" class="after-image" src="${artifactUrl(afterId)}" alt="after" draggable="false" style="clip-path: inset(0 0 0 50%)">
          <div class="compare-divider" id="compare-divider"></div>
          <span class="tag left">source</span><span class="tag right">candidate</span>
        </div>
        <input id="compare-range" class="compare-range" type="range" min="0" max="100" value="50">
        <p class="muted small">Same camera, scale, lighting and size. Left is the source, right is the candidate.</p>` :
        `<p class="muted">No preview is available for this candidate.</p>`}
      </article>
      <article class="card">
        <h2>${esc(candidate.label)}</h2>
        <table class="kv">
          <tr><th>Checks</th><td>${pill(stateRu[v.status] || v.status, v.status)}</td></tr>
          <tr><th>Level</th><td>${esc(v.acceptance_level || "—")}</td></tr>
          <tr><th>Triangles</th><td>${num(m.triangles_before)} → ${num(m.triangles_after)} (${pct(m.triangle_reduction)})</td></tr>
          <tr><th>Vertices</th><td>${num(m.vertices_before)} → ${num(m.vertices_after)}</td></tr>
          <tr><th>Silhouette error</th><td>${pct(m.silhouette_error)}</td></tr>
          <tr><th>Normal error</th><td>${pct(m.normal_error)}</td></tr>
          <tr><th>UV error</th><td>${pct(m.uv_error)}</td></tr>
          <tr><th>BBox error</th><td>${pct(m.bounding_box_error)}</td></tr>
          <tr><th>New UV seams</th><td>${num(m.new_uv_seams)}</td></tr>
          <tr><th>Evidence</th><td>${esc(candidate.evidence)} · hardware FPS not measured</td></tr>
          <tr><th>Review</th><td>${pill(stateRu[candidate.review.status] || candidate.review.status, candidate.review.status)}</td></tr>
        </table>
        ${(v.errors || []).length ? `<div class="list error-list">${v.errors.map((e) => `<div>${esc(e)}</div>`).join("")}</div>` : ""}
        ${(v.not_checked || []).length ? `<p class="muted small">Not checked: ${v.not_checked.map(esc).join(", ")}</p>` : ""}
        <div class="actions">
          <button class="btn primary" data-decide="approve" ${v.status === "passed" ? "" : "disabled"}>Approve</button>
          <button class="btn ghost" data-decide="reject">Reject</button>
          <button class="btn ghost" data-decide="preserve">Preserve original</button>
        </div>
      </article>
      <article class="card">
        <h2>AI advisory</h2>
        ${proposal ? `
          <table class="kv">
            <tr><th>Decision</th><td>${esc(proposal.decision)}</td></tr>
            <tr><th>Suggestion</th><td>${esc(proposal.selected_label || "—")}${proposalCandidate === candidate.id ? " (this candidate)" : ""}</td></tr>
            <tr><th>Confidence</th><td>${pct(proposal.confidence)}</td></tr>
            <tr><th>Provider</th><td>${esc(proposal.provider)} / ${esc(proposal.model)}</td></tr>
          </table>
          <p>${esc(proposal.explanation)}</p>
          <p class="muted small">Advisory only. Metrics and checks remain authoritative; a human decision is still required by the safe policy.</p>
        ` : `<p class="muted">No AI advisory for this run.</p>`}
        ${S.run.usage ? `<p class="muted small">${num(S.run.usage.requests)} request(s) · ${num(S.run.usage.total_tokens)} reported tokens · cost unknown</p>` : ""}
      </article>
    </div>`;
  $$("#tab-compare [data-cand]").forEach((btn) => {
    btn.onclick = () => { S.selectedCandidate = btn.dataset.cand; renderCompare(); };
  });
  $$("#tab-compare [data-mode]").forEach((btn) => {
    btn.onclick = () => { S.mode = btn.dataset.mode; renderCompare(); };
  });
  $$("#tab-compare [data-decide]").forEach((btn) => {
    btn.onclick = () => decide(candidate.id, btn.dataset.decide);
  });
  const range = $("#compare-range");
  if (range) range.oninput = () => {
    const value = Number(range.value);
    $("#after-image").style.clipPath = `inset(0 0 0 ${value}%)`;
    $("#compare-divider").style.left = `${value}%`;
  };
}

async function decide(candidateId, action) {
  try {
    await api(`/api/v1/candidates/${candidateId}/decision`, {
      method: "POST", body: { action, actor: "local-user" },
    });
    notice(action === "approve" ? "Candidate approved." : "Decision recorded.");
    await refreshRun();
  } catch (err) {
    setError(err.message);
  }
}

async function watchVerification(exportId, previous, attempt = 0) {
  if (!exportId || attempt > 300) return;
  try {
    const value = await api(`/api/v1/exports/${exportId}`);
    const checked = value.verify && value.verify.checked_at;
    if (checked && checked !== previous) {
      S.selectedExport = exportId;
      await refresh();
      return;
    }
  } catch (_) { /* retry */ }
  setTimeout(() => watchVerification(exportId, previous, attempt + 1), 1000);
}

async function watchExport(exportId, attempt = 0) {
  if (!exportId || attempt > 300) return;
  try {
    const value = await api(`/api/v1/exports/${exportId}`);
    if (value.state === "ready" || value.state === "failed") {
      S.selectedExport = exportId;
      await refresh();
      return;
    }
  } catch (_) { /* the next poll retries */ }
  setTimeout(() => watchExport(exportId, attempt + 1), 1000);
}

async function exportCandidate(candidateId) {
  const candidate = S.candidates.find((c) => c.id === candidateId);
  if (!candidate || !S.run) return;
  try {
    notice("Verifying and publishing a separate tree…");
    const result = await api(`/api/v1/runs/${S.run.id}/exports`, {
      method: "POST",
      headers: { "Idempotency-Key": `ui-export-${candidate.id}-${Date.now()}` },
      body: { candidate_id: candidate.id, actor: "local-user" },
    });
    S.selectedExport = result.export_id;
    await refresh();
    watchExport(result.export_id);
  } catch (err) {
    setError(err.message);
  }
}

async function exportPack() {
  if (!S.run) return;
  try {
    notice("Verifying and publishing the approved asset overlay…");
    const result = await api(`/api/v1/runs/${S.run.id}/exports`, {
      method: "POST",
      headers: { "Idempotency-Key": `ui-pack-${S.run.id}-${Date.now()}` },
      body: { pack: true, actor: "local-user" },
    });
    S.selectedExport = result.export_id;
    await refresh();
    watchExport(result.export_id);
  } catch (err) {
    setError(err.message);
  }
}

function isExportable(candidate) {
  if (!candidate || candidate.validation.status !== "passed") return false;
  if (["approved", "approved_by_policy"].includes(candidate.review.status)) return true;
  const policy = (S.run && S.run.policy) || S.project.policy || {};
  return policy.name === "auto-safe"
    && candidate.status === "ready"
    && !(candidate.risks || []).length;
}

function renderBuild() {
  const el = $("#tab-build");
  if (!S.project) { el.innerHTML = ""; return; }
  const selected = S.exports.find((e) => e.id === S.selectedExport) || S.exports[0];
  const isPack = S.run && S.run.kind === "asset_pack";
  const approved = S.candidates.filter(isExportable);
  const exportTarget = approved.find((c) => c.id === S.selectedCandidate) || approved[0];
  el.innerHTML = `
    <div class="grid two">
      <article class="card">
        <h2>Export</h2>
        <p class="muted">A separate tree is published under <code>exports/&lt;id&gt;/</code>. The source and mods are not modified.</p>
        <button id="export-candidate" class="btn primary" ${(isPack ? approved.length : exportTarget) ? "" : "disabled"}>
          ${isPack ? `Export approved pack (${approved.length} assets)` :
            `Export ${exportTarget ? esc(exportTarget.label) : "approved candidate"}`}
        </button>
        ${S.exports.length ? `<table class="data"><thead><tr><th>Build</th><th>State</th><th>Verification</th></tr></thead>
          <tbody>${S.exports.map((e) => `<tr class="${e.id === (selected || {}).id ? "selected" : ""}">
            <td><button class="link" data-export="${e.id}">${esc(short(e.id))}</button><br><small class="muted">${esc(e.created_at || "")}</small></td>
            <td>${pill(stateRu[e.state] || e.state, e.state)}</td>
            <td>${e.verify ? pill(stateRu[e.verify.status] || e.verify.status, e.verify.status) : pill("not checked", "not_checked")}</td>
          </tr>`).join("")}</tbody></table>` : `<p class="muted">No exports yet.</p>`}
      </article>
      <article class="card">
        <h2>Manifest</h2>
        ${selected ? renderManifest(selected) : `<p class="muted">No build selected.</p>`}
      </article>
    </div>`;
  const button = $("#export-candidate");
  if (button) button.onclick = () => {
    if (isPack) exportPack();
    else if (exportTarget) exportCandidate(exportTarget.id);
  };
  $$("#tab-build [data-export]").forEach((btn) => {
    btn.onclick = () => {
      S.selectedExport = btn.dataset.export;
      renderBuild();
    };
  });
  const verify = $("#verify-export");
  if (verify) verify.onclick = async () => {
    try {
      const before = selected.verify ? selected.verify.checked_at : null;
      await api(`/api/v1/exports/${selected.id}/verify`, { method: "POST", body: {} });
      notice("Verification started.");
      watchVerification(selected.id, before);
    } catch (err) { setError(err.message); }
  };
  const openFolder = $("#open-export-folder");
  if (openFolder) openFolder.onclick = async () => {
    try {
      await api(`/api/v1/exports/${selected.id}/open-folder`, {
        method: "POST", body: {},
      });
    } catch (err) { setError(err.message); }
  };
}

function renderManifest(exportValue) {
  const manifest = exportValue.manifest || {};
  const output = manifest.output || {};
  const assets = manifest.assets || [];
  const verify = exportValue.verify;
  return `
    <table class="kv">
      <tr><th>ID</th><td class="mono">${esc(exportValue.id)}</td></tr>
      <tr><th>Product</th><td>${esc(manifest.product || "asset-overlay")}</td></tr>
      ${assets.length ? `<tr><th>Assets</th><td>${num(assets.length)}</td></tr>` :
        `<tr><th>Output</th><td class="mono">${esc(output.path || "—")}</td></tr>
         <tr><th>SHA-256</th><td class="mono">${esc(short(output.sha256, 24))}</td></tr>
         <tr><th>Size</th><td>${bytes(output.size)}</td></tr>`}
      <tr><th>Checks</th><td>${esc((manifest.checks || {}).status || "—")}</td></tr>
      <tr><th>Hardware FPS</th><td>not measured</td></tr>
      <tr><th>Gameplay</th><td>not checked</td></tr>
    </table>
    ${assets.length ? `<h3>Assets</h3>
      <table class="data"><thead><tr><th>Virtual path</th><th>Triangles</th><th>SHA-256</th></tr></thead>
      <tbody>${assets.map((a) => `<tr><td class="mono">${esc(a.virtual_path)}</td>
        <td>${num(a.triangles_before)} → ${num(a.triangles_after)}</td>
        <td class="mono">${esc(short(a.output_sha256))}</td></tr>`).join("")}</tbody></table>` : ""}
    <h3>Files</h3>
    <table class="data"><thead><tr><th>Path</th><th>Type</th><th>Size</th><th>Hash</th></tr></thead>
      <tbody>${(manifest.files || []).map((f) => `<tr><td class="mono">${esc(f.path)}</td>
        <td>${esc(f.kind)}</td><td>${bytes(f.size)}</td><td class="mono">${esc(short(f.sha256))}</td></tr>`).join("")}</tbody></table>
    ${verify ? `<div class="list ${verify.status === "passed" ? "ok-list" : "error-list"}">
      <div>Verify: ${esc(verify.status)} · files ${num(verify.files_checked)} · reproducible: ${verify.reproducible === null ? "n/a" : esc(String(verify.reproducible))}</div>
      ${(verify.failures || []).map((f) => `<div>${esc(f)}</div>`).join("")}
    </div>` : ""}
    <div class="actions">
      <button id="verify-export" class="btn ghost">Verify build</button>
      ${exportValue.exists ? `<button id="open-export-folder" class="btn ghost">Open export folder</button>` : ""}
      <a class="btn ghost" href="/api/v1/artifacts/${encodeURIComponent(((manifest.files || []).find((f) => f.kind === "recipe") || {}).artifact_id || "")}" ${((manifest.files || []).find((f) => f.kind === "recipe")) ? "" : "hidden"}>recipe.json</a>
    </div>`;
}

function renderSettings() {
  const el = $("#tab-settings");
  if (!S.project) { el.innerHTML = ""; return; }
  el.innerHTML = `
    <div class="grid two">
      <article class="card">
        <h2>Project</h2>
        <div class="form-grid">
          <label>Profile <select id="settings-profile">
            ${["static_prop", "building", "clutter", "foliage", "interior", "weapon"].map((p) =>
              `<option ${p === S.project.profile ? "selected" : ""}>${p}</option>`).join("")}
          </select></label>
          <label>Policy <select id="settings-policy">
            <option value="safe" ${S.project.policy.name === "safe" ? "selected" : ""}>safe</option>
            <option value="auto-safe" ${S.project.policy.name === "auto-safe" ? "selected" : ""}>auto-safe</option>
          </select></label>
          <label>Workers <input id="settings-workers" type="number" min="1" max="4" value="${esc(S.project.workers || 1)}"></label>
        </div>
        <button id="save-settings" class="btn primary">Save</button>
      </article>
      <article class="card">
        <h2>AI provider (legacy advisory)</h2>
        <p>${pill(S.project.provider && S.project.provider.configured
          ? "key configured" : "no key configured",
          S.project.provider && S.project.provider.configured ? "passed" : "not_checked")}</p>
        <p class="muted small">For multiple providers, local endpoints and the bounded agent, use the <strong>Agent</strong> tab. This card only configures the legacy one-shot advisory.</p>
        <div class="form-grid">
          <label>Provider <select id="provider-id">
            <option value="none" ${(S.project.provider || {}).id === "none" ? "selected" : ""}>None (offline)</option>
            <option value="openai" ${(S.project.provider || {}).id === "openai" ? "selected" : ""}>OpenAI (advisory, text-only)</option>
          </select></label>
          <label>Model id <input id="provider-model" value="${esc((S.project.provider || {}).model || "")}" placeholder="your model id"></label>
        </div>
        <div class="form-row">
          <label class="grow">API key <input id="provider-key" type="password" autocomplete="off" placeholder="never displayed or exported"></label>
          <label class="inline"><input id="provider-persist" type="checkbox"> Store with Windows DPAPI</label>
        </div>
        <div class="actions">
          <button id="save-provider" class="btn primary">Save provider</button>
          <button id="save-key" class="btn ghost">Save key</button>
          <button id="test-provider" class="btn ghost">Test credentials</button>
          <button id="delete-key" class="btn danger">Delete key</button>
        </div>
        <ul class="plain-list">
          <li>The key stays in memory unless DPAPI persistence is selected.</li>
          <li>Only candidate labels and numeric metrics are sent. Images are never uploaded.</li>
          <li>AI is advisory: it cannot approve, export or change measurements.</li>
          <li>Costs are tokens reported by the provider; no dollar cap is implied.</li>
        </ul>
        <p class="muted small">The server binds to loopback only. Host, Origin and the CSRF token are checked. No telemetry.</p>
      </article>
    </div>`;
  const save = $("#save-settings");
  if (save) save.onclick = async () => {
    try {
      S.project = await api(`/api/v1/projects/${S.project.id}`, {
        method: "PATCH",
        body: {
          profile: $("#settings-profile").value,
          policy: { name: $("#settings-policy").value },
          workers: Number($("#settings-workers").value),
        },
      });
      notice("Settings saved.");
      render();
    } catch (err) { setError(err.message); }
  };
  const saveProvider = $("#save-provider");
  if (saveProvider) saveProvider.onclick = async () => {
    try {
      S.project = await api(`/api/v1/projects/${S.project.id}`, {
        method: "PATCH",
        body: { provider: {
          id: $("#provider-id").value,
          model: $("#provider-model").value.trim(),
        } },
      });
      notice("Provider settings saved.");
      render();
    } catch (err) { setError(err.message); }
  };
  const saveKey = $("#save-key");
  if (saveKey) saveKey.onclick = async () => {
    const field = $("#provider-key");
    const value = field.value;
    if (!value) { setError("Enter an API key."); return; }
    try {
      await api("/api/v1/providers/openai/credentials", {
        method: "POST",
        body: { api_key: value, persist: $("#provider-persist").checked },
      });
      field.value = "";
      notice("Key stored. It is never displayed or exported.");
      S.project = await api(`/api/v1/projects/${S.project.id}`);
      render();
    } catch (err) { setError(err.message); }
  };
  const testProvider = $("#test-provider");
  if (testProvider) testProvider.onclick = async () => {
    try {
      const result = await api(
        `/api/v1/projects/${S.project.id}/provider/test`,
        { method: "POST", body: {} });
      notice(`Credentials accepted for ${result.model}.`);
    } catch (err) { setError(err.message); }
  };
  const deleteKey = $("#delete-key");
  if (deleteKey) deleteKey.onclick = async () => {
    try {
      await api("/api/v1/providers/openai/credentials", { method: "DELETE" });
      S.project = await api(`/api/v1/projects/${S.project.id}`);
      notice("Stored key removed from this application.");
      render();
    } catch (err) { setError(err.message); }
  };
}

/* ---------------------------------------------------------------- agent */
function providerOptions() {
  return (S.providers || []).filter((p) => p.available).map((p) =>
    `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join("");
}

function connectionOptions() {
  return `<option value="">— provider preset (no saved connection) —</option>` +
    (S.connections || []).map((c) =>
      `<option value="${esc(c.id)}">${esc(c.label)} · ${esc(c.model)}${c.configured ? "" : " (no key)"}</option>`).join("");
}

function renderPackCatalog() {
  const catalog = S.catalog || { assets: [], total: 0 };
  return `<article class="card section-gap">
    <h2>Pack catalog <span class="muted small">${num(catalog.total)} winning NIFs</span></h2>
    <p class="muted">Search the resolved file-layer snapshot. Select explicit virtual paths; the batch cap is a safety limit, not the scope choice.</p>
    <div class="form-row">
      <label class="grow">Search <input id="catalog-query" value="${esc(catalog.query || "")}" placeholder="meshes/..."></label>
      <button id="catalog-search" class="btn ghost">Search</button>
      <button id="catalog-all" class="btn ghost">Select all</button>
      <button id="catalog-none" class="btn ghost">Clear</button>
    </div>
    <div class="catalog-list">${(catalog.assets || []).map((asset) => `
      <label class="inline catalog-row">
        <input type="checkbox" data-catalog-asset value="${esc(asset.virtual_path)}" ${S.selectedAssets.has(asset.virtual_path) ? "checked" : ""}>
        <span class="mono">${esc(asset.virtual_path)}</span>
        <small class="muted">${bytes(asset.bytes)} · ${esc(asset.source_type)}${asset.archive ? " · " + esc(asset.archive) : ""}${(asset.shadowed_by || []).length ? " · shadowed" : ""}</small>
      </label>`).join("") || `<p class="muted">No winning NIFs match.</p>`}</div>
    <p class="muted small">Textures are resolved from the same winning VFS snapshot; a BSA texture can be overridden by a loose mod texture.</p>
  </article>`;
}

function renderAgent() {
  const el = $("#tab-agent");
  if (!S.project) { el.innerHTML = ""; return; }
  const run = S.agentRun;
  const state = run ? run.state : "idle";
  const capabilities = (run && run.capabilities) || {};
  const usage = (run && run.usage) || null;
  const steps = (run && run.steps) || [];
  const tools = (run && run.tool_calls) || [];
  const candidates = (run && run.candidates) || [];
  const proposals = (run && run.proposals) || [];
  el.innerHTML = `
    ${S.project.kind === "asset_pack" ? renderPackCatalog() : ""}
    <div class="grid two">
      <article class="card">
        <h2>Connection</h2>
        <p class="muted">A connection is a provider, protocol, endpoint and model. The key is stored by the backend and never shown.</p>
        <div class="form-grid">
          <label>Provider <select id="agent-provider">${providerOptions()}</select></label>
          <label>Model id <input id="agent-model" placeholder="model id"></label>
          <label>Base URL (custom/local only) <input id="agent-base-url" placeholder="https://…/v1/chat/completions"></label>
          <label>Saved connection <select id="agent-connection">${connectionOptions()}</select></label>
        </div>
        <div class="form-row">
          <label class="inline"><input id="conn-images" type="checkbox"> images</label>
          <label class="inline"><input id="conn-tools" type="checkbox" checked> native tools</label>
          <label class="inline"><input id="conn-http-local" type="checkbox"> allow plain HTTP on loopback/LAN</label>
        </div>
        <div class="form-row">
          <label class="grow">API key <input id="conn-key" type="password" autocomplete="off" placeholder="never displayed or exported"></label>
          <label class="inline"><input id="conn-persist" type="checkbox"> DPAPI</label>
        </div>
        <div class="actions">
          <button id="conn-create" class="btn primary">Save connection</button>
          <button id="conn-key-save" class="btn ghost">Save key for selected</button>
          <button id="conn-test" class="btn ghost">Test selected</button>
          <button id="conn-delete" class="btn danger">Delete selected</button>
        </div>
        ${(S.connections || []).length ? `<table class="data"><thead><tr><th>Connection</th><th>Provider</th><th>Model</th><th>Key</th></tr></thead>
          <tbody>${S.connections.map((c) => `<tr><td>${esc(c.label)}<br><small class="mono">${esc(short(c.id))}</small></td>
            <td>${esc(c.provider)}<br><small>${esc(c.protocol)}</small></td><td>${esc(c.model)}</td>
            <td>${pill(c.configured ? "configured" : "no key", c.configured ? "passed" : "not_checked")}</td></tr>`).join("")}</tbody></table>` :
          `<p class="muted">No saved connections yet.</p>`}
        <p class="muted small">Capabilities are declared, not guessed from a model name. A text-only connection cannot sign a visual review.</p>
      </article>
      <article class="card">
        <h2>${S.project.kind === "asset_pack" ? "Bounded batch agent" : "Bounded agent run"}</h2>
        <p class="muted">The agent may call only typed tools. It cannot run a shell, approve or export. A human still reviews the result.</p>
        <label>Goal <textarea id="agent-goal" rows="3" placeholder="e.g. reduce triangles, keep the sign and silhouette, target New 3DS"></textarea></label>
        <div class="form-row">
          <label>Steps <input id="agent-steps" type="number" min="1" max="40" value="8"></label>
          <label>Tool calls <input id="agent-tool-calls" type="number" min="1" max="100" value="12"></label>
          <label>Candidates <input id="agent-candidates" type="number" min="1" max="8" value="3"></label>
          <label>Images <input id="agent-images" type="number" min="0" max="50" value="8"></label>
          <label>Requests <input id="agent-requests" type="number" min="1" max="50" value="8"></label>
        </div>
        <label class="inline"><input id="agent-consent" type="checkbox"> I consent to sending the goal, asset metadata, metrics and tool results to this provider</label>
        <label class="inline"><input id="agent-images-consent" type="checkbox"> I consent to sending rendered preview images</label>
        <label class="inline"><input id="agent-json-consent" type="checkbox"> Use the bounded JSON action protocol if the model has no native tools</label>
        <button id="agent-start" class="btn primary">${S.project.kind === "asset_pack" ? "Start batch agent" : "Start agent"}</button>
        <p class="muted small">No source NIF/BSA/ESM or whole folders are uploaded. Images are offline renders, not PICA200 captures. Costs are unknown without a verified tariff.</p>
      </article>
    </div>
    ${run ? `
    <div class="live-head section-gap">
      <div>
        <h2>${esc(state)}</h2>
        <p class="muted">${esc(run.provider)} / ${esc(run.model)} · ${esc(run.protocol)} · ${esc(run.id)}</p>
        ${run.mock ? pill("scripted test provider — not live evidence", "not_checked") : ""}
        ${run.stop_reason ? `<p class="muted small">stop: ${esc(run.stop_reason)}</p>` : ""}
      </div>
      <div class="actions">
        <button class="btn ghost" data-agent="pause" ${state === "running" || state === "waiting_tool" ? "" : "disabled"}>Pause</button>
        <button class="btn ghost" data-agent="resume" ${state === "paused" ? "" : "disabled"}>Resume</button>
        <button class="btn danger" data-agent="cancel" ${["completed", "failed", "cancelled", "interrupted", "waiting_user"].includes(state) ? "disabled" : ""}>Stop</button>
      </div>
    </div>
    <div class="grid three">
      <article class="card stat"><span>Requests</span><strong>${usage ? num(usage.requests) : "—"}</strong><small>${usage ? num(usage.total_tokens) + " tokens" : "no calls"}</small></article>
      <article class="card stat"><span>Images sent</span><strong>${usage ? num(usage.images) : "—"}</strong><small>${capabilities.images ? "vision declared" : "text-only"}</small></article>
      <article class="card stat"><span>Unknown usage</span><strong>${usage ? num(usage.unknown) : "—"}</strong><small>cost unknown · no dollar cap</small></article>
    </div>
    ${(run.children || []).length ? `<article class="card section-gap">
      <h2>Assets in this batch</h2>
      <table class="data"><thead><tr><th>Asset</th><th>State</th><th>Candidates</th><th>Proposals</th></tr></thead>
        <tbody>${run.children.map((child) => `<tr>
          <td class="mono">${esc((child.scope || {}).virtual_path || "—")}</td>
          <td>${pill(child.state, child.state)}</td>
          <td>${num(child.candidates)}</td>
          <td>${num(child.proposals)}</td>
        </tr>`).join("")}</tbody></table>
      <p class="muted small">Per-asset proposals are independent; partial failures remain visible. Texture support: ${esc((run.scope || {}).texture_support || "unknown")}.</p>
    </article>` : ""}
    <div class="grid two">
      <article class="card">
        <h2>Steps</h2>
        <table class="data"><thead><tr><th>#</th><th>Kind</th><th>State</th><th>Evidence</th></tr></thead>
          <tbody>${steps.map((step) => `<tr><td>${num(step.index)}</td><td>${esc(step.kind)}</td>
            <td>${pill(step.state, step.state)}</td><td>${esc(agentStepText(step))}</td></tr>`).join("") || `<tr><td colspan="4" class="muted">No steps yet.</td></tr>`}</tbody></table>
      </article>
      <article class="card">
        <h2>Tool calls</h2>
        ${tools.length ? tools.map((call) => `<details class="tool-call">
          <summary>${pill(call.state, call.state)} <strong>${esc(call.tool)}</strong>
            <span class="mono">${esc(JSON.stringify(call.args))}</span></summary>
          <pre class="mono small">${esc(JSON.stringify(call.result, null, 2))}</pre>
          ${call.error ? `<p class="error">${esc(call.error)}</p>` : ""}
        </details>`).join("") : `<p class="muted">No tool calls yet.</p>`}
      </article>
    </div>
    <article class="card section-gap">
      <h2>Candidates and visual evidence</h2>
      ${candidates.length ? `<div class="candidate-strip">${candidates.map((c) => `
        <div class="candidate-chip">
          <span>${esc(c.label)}</span>${pill(c.status, c.status)}
          <small>${pct((c.metrics || {}).triangle_reduction)} less · checks ${esc((c.validation || {}).status || "—")}</small>
          ${agentCandidateImages(c)}
          <div class="actions">
            <button class="btn small primary" data-agent-decide="approve" data-candidate="${esc(c.id)}"
              ${(c.validation || {}).status === "passed" ? "" : "disabled"}>Approve</button>
            <button class="btn small ghost" data-agent-decide="reject" data-candidate="${esc(c.id)}">Reject</button>
            <button class="btn small ghost" data-agent-export="${esc(c.id)}"
              ${["approved", "approved_by_policy"].includes((c.review || {}).status) ? "" : "disabled"}>Export</button>
          </div>
        </div>`).join("")}</div>` : `<p class="muted">No candidates yet.</p>`}
      <p class="muted small">Previews use the source camera. If textures were material colours, a texture-preservation claim is not allowed.</p>
    </article>
    <article class="card section-gap">
      <h2>Proposal (not an approval)</h2>
      ${proposals.length ? proposals.map((p) => `<div>
        <p><strong>${esc(p.decision)}</strong> ${p.candidate_id ? `· candidate <span class="mono">${esc(short(p.candidate_id))}</span>` : ""}</p>
        <p>${esc(p.explanation)}</p>
      </div>`).join("") : `<p class="muted">No proposal yet.</p>`}
      <p class="muted small">Approve each candidate above. Export and verification are separate steps.</p>
      ${run.scope_kind === "asset_pack" ? `<button id="agent-export-pack" class="btn primary">Export approved pack</button>` : ""}
    </article>` : ""}`;
  bindAgentControls();
}

function agentStepText(step) {
  const output = step.output || {};
  if (output.tool) return `tool ${output.tool}`;
  if (output.tool_calls && output.tool_calls.length) {
    return output.tool_calls.map((c) => c.name).join(", ");
  }
  if (output.text) return String(output.text).slice(0, 120);
  if (output.error) return String(output.error).slice(0, 120);
  return "";
}

function agentCandidateImages(candidate) {
  const artifacts = candidate.artifacts || {};
  const label = candidate.label || "";
  const after = artifacts[`${label}/three_quarter/shaded`];
  const before = Object.entries(artifacts).find(([key]) =>
    key.endsWith("/source_three_quarter/shaded"));
  if (!after) return "";
  return `<div class="compare-frame small-frame">
    ${before ? `<img src="${artifactUrl(before[1])}" alt="before">` : ""}
    <img src="${artifactUrl(after)}" alt="after">
    <span class="tag left">source</span><span class="tag right">candidate</span>
  </div>`;
}

function bindAgentControls() {
  const start = $("#agent-start");
  if (start) start.onclick = startAgent;
  const create = $("#conn-create");
  if (create) create.onclick = createConnection;
  const saveKey = $("#conn-key-save");
  if (saveKey) saveKey.onclick = saveConnectionKey;
  const test = $("#conn-test");
  if (test) test.onclick = testConnection;
  const remove = $("#conn-delete");
  if (remove) remove.onclick = deleteConnection;
  $$("#tab-agent [data-agent]").forEach((btn) => {
    btn.onclick = () => agentAction(btn.dataset.agent);
  });
  $$("#tab-agent [data-agent-decide]").forEach((btn) => {
    btn.onclick = () => agentDecide(btn.dataset.candidate,
                                    btn.dataset.agentDecide);
  });
  $$("#tab-agent [data-agent-export]").forEach((btn) => {
    btn.onclick = () => agentExport(btn.dataset.agentExport);
  });
  const search = $("#catalog-search");
  if (search) search.onclick = () => loadCatalog($("#catalog-query").value);
  const all = $("#catalog-all");
  if (all) all.onclick = () => {
    $$("[data-catalog-asset]").forEach((input) => {
      input.checked = true;
      S.selectedAssets.add(input.value);
    });
  };
  const none = $("#catalog-none");
  if (none) none.onclick = () => {
    S.selectedAssets.clear();
    $$("[data-catalog-asset]").forEach((input) => { input.checked = false; });
  };
  $$("[data-catalog-asset]").forEach((input) => {
    input.onchange = () => {
      if (input.checked) S.selectedAssets.add(input.value);
      else S.selectedAssets.delete(input.value);
    };
  });
  const exportPack = $("#agent-export-pack");
  if (exportPack) exportPack.onclick = agentExportPack;
}

async function agentExportPack() {
  if (!S.agentRun) return;
  try {
    notice("Verifying and publishing the approved pack overlay…");
    const result = await api(
      `/api/v1/runs/${S.agentRun.run_id}/exports`, {
        method: "POST",
        headers: {
          "Idempotency-Key": `ui-agent-pack-${S.agentRun.id}-${Date.now()}`,
        },
        body: { pack: true, actor: "local-user" },
      });
    S.selectedExport = result.export_id;
    await refresh();
    watchExport(result.export_id);
  } catch (err) { setError(err.message); }
}

async function loadCatalog(query) {
  if (!S.project) return;
  try {
    S.catalog = await api(
      `/api/v1/projects/${S.project.id}/catalog?query=${encodeURIComponent(query || "")}&limit=100`);
    renderAgent();
  } catch (err) { setError(err.message); }
}

async function createConnection() {
  try {
    const provider = $("#agent-provider").value;
    const body = {
      provider,
      model: $("#agent-model").value.trim(),
      base_url: $("#agent-base-url").value.trim() || null,
      capabilities: {
        images: $("#conn-images").checked,
        tool_calls: $("#conn-tools").checked,
        source: "user-declared",
      },
      allow_http_local: provider === "local" || $("#conn-http-local").checked,
    };
    if (!body.model) throw new Error("Enter a model id.");
    const connection = await api(
      `/api/v1/projects/${S.project.id}/connections`,
      { method: "POST", body });
    const key = $("#conn-key").value;
    if (key) {
      await api(`/api/v1/connections/${connection.id}/credentials`, {
        method: "POST",
        body: { api_key: key, persist: $("#conn-persist").checked },
      });
      $("#conn-key").value = "";
    }
    notice("Connection saved. The key is never displayed.");
    await refresh();
  } catch (err) { setError(err.message); }
}

async function saveConnectionKey() {
  const id = $("#agent-connection").value;
  const key = $("#conn-key").value;
  if (!id) { setError("Select a saved connection first."); return; }
  if (!key) { setError("Enter an API key."); return; }
  try {
    await api(`/api/v1/connections/${id}/credentials`, {
      method: "POST",
      body: { api_key: key, persist: $("#conn-persist").checked },
    });
    $("#conn-key").value = "";
    notice("Key stored for the selected connection.");
    await refresh();
  } catch (err) { setError(err.message); }
}

async function testConnection() {
  const id = $("#agent-connection").value;
  if (!id) { setError("Select a saved connection first."); return; }
  try {
    const result = await api(`/api/v1/connections/${id}/test`, {
      method: "POST", body: {},
    });
    notice(`Connection accepted for ${result.model}. Capabilities: ${JSON.stringify(result.capabilities)}`);
  } catch (err) { setError(err.message); }
}

async function deleteConnection() {
  const id = $("#agent-connection").value;
  if (!id) { setError("Select a saved connection first."); return; }
  try {
    await api(`/api/v1/connections/${id}`, { method: "DELETE" });
    notice("Connection and its stored key were removed from this application.");
    await refresh();
  } catch (err) { setError(err.message); }
}

async function startAgent() {
  if (!S.project) return;
  if (S.project.kind === "asset_pack") return startPackAgent();
  const goal = $("#agent-goal").value.trim();
  if (!goal) { setError("Describe the goal first."); return; }
  if (!$("#agent-consent").checked) {
    setError("Explicit consent is required before sending evidence.");
    return;
  }
  try {
    const connectionId = $("#agent-connection").value;
    const payload = {
      goal,
      consent: true,
      images_consent: $("#agent-images-consent").checked,
      json_actions_consent: $("#agent-json-consent").checked,
      budget: {
        max_steps: Number($("#agent-steps").value),
        max_tool_calls: Number($("#agent-tool-calls").value),
        max_candidates: Number($("#agent-candidates").value),
        max_images: Number($("#agent-images").value),
        max_requests: Number($("#agent-requests").value),
      },
    };
    if (connectionId) {
      payload.connection_id = connectionId;
    } else {
      const providerId = $("#agent-provider").value;
      payload.provider = providerId;
      payload.model = $("#agent-model").value.trim();
      payload.base_url = $("#agent-base-url").value.trim() || null;
      payload.capabilities = {
        images: $("#conn-images").checked,
        tool_calls: $("#conn-tools").checked,
        source: "user-declared",
      };
      payload.allow_http_local = providerId === "local"
        || $("#conn-http-local").checked;
    }
    notice("Starting the bounded agent…");
    S.agentRun = await api(
      `/api/v1/projects/${S.project.id}/agent-runs`,
      { method: "POST", body: payload });
    S.agentEvents = [];
    showTab("agent");
    openAgentStream(S.agentRun.id);
    await refresh();
  } catch (err) { setError(err.message); }
}

async function startPackAgent() {
  if (!S.project) return;
  const goal = $("#agent-goal").value.trim();
  if (!goal) { setError("Describe the goal first."); return; }
  if (!$("#agent-consent").checked) {
    setError("Explicit consent is required before sending evidence.");
    return;
  }
  const selected = Array.from(S.selectedAssets);
  if (!selected.length) {
    setError("Select at least one winning NIF in the pack catalog.");
    return;
  }
  try {
    const connectionId = $("#agent-connection").value;
    const payload = {
      goal,
      consent: true,
      images_consent: $("#agent-images-consent").checked,
      json_actions_consent: $("#agent-json-consent").checked,
      assets: selected,
      limit: Math.max(1, Math.min(32, selected.length)),
      budget: {
        max_steps: Number($("#agent-steps").value),
        max_tool_calls: Number($("#agent-tool-calls").value),
        max_candidates: Number($("#agent-candidates").value),
        max_images: Number($("#agent-images").value),
        max_requests: Number($("#agent-requests").value),
      },
    };
    if (connectionId) {
      payload.connection_id = connectionId;
    } else {
      const providerId = $("#agent-provider").value;
      payload.provider = providerId;
      payload.model = $("#agent-model").value.trim();
      payload.base_url = $("#agent-base-url").value.trim() || null;
      payload.capabilities = {
        images: $("#conn-images").checked,
        tool_calls: $("#conn-tools").checked,
        source: "user-declared",
      };
      payload.allow_http_local = providerId === "local"
        || $("#conn-http-local").checked;
    }
    notice(`Starting the batch agent for ${selected.length} asset(s)…`);
    S.agentRun = await api(
      `/api/v1/projects/${S.project.id}/agent-pack-runs`,
      { method: "POST", body: payload });
    S.agentEvents = [];
    showTab("agent");
    openAgentStream(S.agentRun.id);
    await refresh();
  } catch (err) { setError(err.message); }
}

async function agentAction(action) {
  if (!S.agentRun) return;
  try {
    S.agentRun = await api(
      `/api/v1/agent-runs/${S.agentRun.id}/${action}`,
      { method: "POST", body: {} });
    renderAgent();
    if (action === "resume") openAgentStream(S.agentRun.id);
  } catch (err) { setError(err.message); }
}

async function agentDecide(candidateId, action) {
  try {
    await api(`/api/v1/candidates/${candidateId}/decision`, {
      method: "POST", body: { action, actor: "local-user" },
    });
    notice(action === "approve" ? "Candidate approved." : "Decision recorded.");
    await refreshAgent();
  } catch (err) { setError(err.message); }
}

async function agentExport(candidateId) {
  if (!S.agentRun) return;
  const candidate = (S.agentRun.candidates || []).find(
    (item) => item.id === candidateId);
  if (!candidate) { setError("Candidate not found."); return; }
  try {
    notice("Verifying and publishing a separate tree…");
    const result = await api(`/api/v1/runs/${candidate.run_id}/exports`, {
      method: "POST",
      headers: { "Idempotency-Key": `ui-agent-export-${candidate.id}-${Date.now()}` },
      body: { candidate_id: candidate.id, actor: "local-user" },
    });
    S.selectedExport = result.export_id;
    await refresh();
    watchExport(result.export_id);
  } catch (err) { setError(err.message); }
}

function openAgentStream(agentRunId) {
  if (S.agentStream) S.agentStream.close();
  if (!agentRunId) return;
  const stream = new EventSource(
    `/api/v1/agent-runs/${agentRunId}/events?after=0`);
  S.agentStream = stream;
  const types = ["agent_started", "agent_running", "agent_model_call",
    "agent_tool_started", "agent_tool_finished", "agent_tool_rejected",
    "agent_tool_failed", "agent_paused", "agent_resumed", "agent_cancelled",
    "agent_finished", "agent_failed", "agent_interrupted",
    "agent_unavailable", "proposal_created", "agent_asset_started",
    "agent_asset_finished", "agent_mock_provider"];
  types.forEach((type) => stream.addEventListener(type,
    (event) => pushAgentEvent(event, type)));
  stream.addEventListener("stream_end", () => stream.close());
  stream.onerror = () => { /* EventSource reconnects; the journal is durable */ };
}

function pushAgentEvent(event, type) {
  let payload = {};
  try { payload = JSON.parse(event.data); } catch (_) { /* ignore */ }
  S.agentEvents.push({ id: Number(event.lastEventId || 0), type, payload });
  if (S.agentEvents.length > 300) S.agentEvents.shift();
  if (["agent_finished", "agent_failed", "agent_cancelled",
       "agent_interrupted", "proposal_created", "agent_tool_finished",
       "agent_tool_rejected", "agent_tool_failed", "agent_asset_started",
       "agent_asset_finished", "agent_mock_provider"].includes(type)) {
    refreshAgent();
  } else {
    renderAgent();
  }
}

async function refreshAgent() {
  if (!S.agentRun) return;
  try {
    S.agentRun = await api(`/api/v1/agent-runs/${S.agentRun.id}`);
    renderAgent();
  } catch (err) { setError(err.message); }
}

/* ---------------------------------------------------------------- setup */
function syncSetupKind() {
  const kind = $("#setup-kind") ? $("#setup-kind").value : "single_asset";
  const pack = kind === "asset_pack";
  $("#single-source-field").classList.toggle("hidden", pack);
  $("#pack-fields").classList.toggle("hidden", !pack);
}

async function createProject() {
  try {
    const kind = $("#setup-kind").value;
    const payload = {
      root: $("#setup-root").value.trim(),
      kind,
      name: $("#setup-name").value.trim(),
      profile: $("#setup-profile").value,
      policy: { name: $("#setup-policy").value },
      workers: Number($("#setup-workers").value),
    };
    if (kind === "asset_pack") {
      payload.sources = {
        data: $("#setup-data").value.trim() || null,
        mods: $("#setup-mods").value.split(/\r?\n/).map((v) => v.trim()).filter(Boolean),
        mo2: $("#setup-mo2").value.trim() || null,
        include_bsa: $("#setup-bsa").checked,
      };
      if (!payload.sources.data && !payload.sources.mo2) {
        throw new Error("Enter a Data folder or an MO2 profile.");
      }
    } else {
      payload.source_path = $("#setup-source").value.trim();
    }
    if (!payload.root) throw new Error("Enter a project folder.");
    S.project = await api("/api/v1/projects", { method: "POST", body: payload });
    notice("Project created. Start an analysis.");
    showTab("overview");
    await refresh();
  } catch (err) {
    setError(err.message);
  }
}

/* ------------------------------------------------------- project opening */
function nativeBridge() {
  return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
}

function resetProjectView() {
  S.run = null;
  S.candidates = [];
  S.exports = [];
  S.selectedCandidate = null;
  S.selectedExport = null;
  S.events = [];
  S.agentRun = null;
  S.agentEvents = [];
  S.connections = [];
  S.catalog = null;
  S.selectedAssets = new Set();
  if (S.stream) S.stream.close();
  S.stream = null;
  if (S.agentStream) S.agentStream.close();
  S.agentStream = null;
}

async function openProject(root) {
  const value = String(root || "").trim();
  if (!value) {
    setError("Enter a project folder.");
    return;
  }
  try {
    notice("Opening project…");
    S.project = await api("/api/v1/projects/open", {
      method: "POST", body: { root: value },
    });
    resetProjectView();
    showTab("overview");
    await refresh();
    notice(`Opened ${S.project.name}.`);
  } catch (err) {
    setError(err.message);
  }
}

async function pickPath(kind) {
  const bridge = nativeBridge();
  if (!bridge) {
    setError("Native file dialogs are only available in the desktop window; type the path instead.");
    return "";
  }
  const methods = {
    project: "pick_project_folder",
    file: "pick_nif",
    data: "pick_data_folder",
    mod: "pick_mod_folder",
    mo2: "pick_mo2_profile",
  };
  const method = methods[kind];
  if (!method || typeof bridge[method] !== "function") return "";
  try {
    return await bridge[method]();
  } catch (err) {
    setError(err.message || String(err));
    return "";
  }
}

function bindPickerButtons() {
  const supported = Boolean(nativeBridge());
  $$("[data-pick-folder], [data-pick-file]").forEach((button) => {
    button.classList.toggle("hidden", !supported);
    button.onclick = async () => {
      const target = button.dataset.pickFolder
        ? $("#" + button.dataset.pickFolder)
        : $("#" + button.dataset.pickFile);
      if (!target) return;
      const kind = button.dataset.pickFolder === "setup-data" ? "data"
        : button.dataset.pickFolder === "setup-mods" ? "mod"
        : button.dataset.pickFolder === "setup-mo2" ? "mo2"
        : button.dataset.pickFolder ? "project" : "file";
      const value = await pickPath(kind);
      if (!value) return;  // cancel: no error, no empty project
      if (target.tagName === "TEXTAREA") {
        const lines = target.value.split(/\r?\n/).map((v) => v.trim()).filter(Boolean);
        if (!lines.includes(value)) lines.push(value);
        target.value = lines.join("\n");
      } else {
        target.value = value;
      }
    };
  });
}

/* ---------------------------------------------------------------- bind */
document.addEventListener("click", (event) => {
  const tab = event.target.closest("#tabs .tab");
  if (tab && !tab.disabled) showTab(tab.dataset.tab);
});
$("#refresh").onclick = refresh;
$("#open-project").onclick = () => {
  const value = $("#open-root").value.trim();
  if (value) openProject(value);
  else setError("Choose or type an existing project folder.");
};
$("#open-existing").onclick = () => openProject($("#open-root").value);
$("#recent-projects").onchange = () => {
  const value = $("#recent-projects").value;
  if (value) openProject(value);
};
$("#project-select").onchange = () => {
  const project = S.projects.find((p) => p.id === $("#project-select").value);
  if (!project || (S.project && project.id === S.project.id)) return;
  S.project = project;
  resetProjectView();
  showTab("overview");
  refresh();
};
$("#open-logs").onclick = async () => {
  const bridge = nativeBridge();
  if (!bridge || typeof bridge.open_log_folder !== "function") return;
  try { await bridge.open_log_folder(); } catch (err) { setError(err.message || String(err)); }
};
window.addEventListener("pywebviewready", bindPickerButtons);
$("#new-project").onclick = () => {
  S.project = null; S.run = null; S.candidates = []; S.exports = [];
  if (S.stream) S.stream.close();
  showSetup(true);
  render();
};
$("#create-project").onclick = createProject;
if ($("#setup-kind")) {
  $("#setup-kind").onchange = syncSetupKind;
  syncSetupKind();
}
$("#modal-close").onclick = () => $("#modal").classList.add("hidden");

bindPickerButtons();
boot();
