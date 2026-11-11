/* CELite locopt dashboard — vanilla JS, no external dependencies. */
"use strict";

const S = {
  data: null,
  token: "",
  tab: "overview",
  compare: [],
  cutFilter: { operation: "", source: "", status: "", cell: "", query: "" },
  viewer: { view: "three_quarter", mode: "slider", slider: 50 },
  logFilter: "",
  logs: [],
  jobs: {},
  refreshTimer: null,
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[ch]));

const num = (value) => {
  const n = Number(value ?? 0);
  return Number.isFinite(n) ? n.toLocaleString("en-US") : String(value ?? "");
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
  return (n > 0 ? "+" : "") + n.toFixed(1) + "%";
};

const cls = (status) => {
  const s = String(status || "").toLowerCase();
  if (["passed", "done", "validated", "good", "approved", "selected"].includes(s)) return "good";
  if (["failed", "bad", "rejected"].includes(s)) return "bad";
  if (["needs_review", "pending", "warn", "recorded"].includes(s)) return "warn";
  return "info";
};

const pill = (text, status) => `<span class="pill ${cls(status)}">${esc(text)}</span>`;

function shortHash(value, size = 12) {
  const text = String(value || "");
  return text ? text.slice(0, size) + (text.length > size ? "…" : "") : "—";
}

async function api(path, options = {}) {
  const opts = { ...options };
  opts.headers = { ...(opts.headers || {}) };
  if (S.token) opts.headers["X-Locopt-Token"] = S.token;
  if (opts.body && typeof opts.body !== "string") {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const response = await fetch(path, opts);
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch (_) {}
    throw new Error(`${response.status}: ${detail}`);
  }
  return response.json();
}

function setError(message) {
  const banner = $("#error-banner");
  if (!message) { banner.classList.add("hidden"); banner.textContent = ""; return; }
  banner.textContent = message;
  banner.classList.remove("hidden");
}

async function refresh({ quiet = false } = {}) {
  try {
    const data = await api("/api/state");
    S.data = data;
    S.token = (data.server && data.server.csrf_token) || S.token;
    if (!quiet) setError("");
    render();
    updateChips();
    updateFooter();
  } catch (err) {
    setError(`Could not load state: ${err.message}`);
  }
}

function updateChips() {
  const data = S.data || {};
  const report = data.report || {};
  const summary = data.summary || {};
  const budget = summary.budget || {};
  const location = data.location || (report.location) || "location";
  $("#location-chip").textContent = `${location} · ${data.selected_candidate || "no candidate"}`;
  const chips = [];
  if (report.status) chips.push(`<span class="chip ${cls(report.status)}">baseline ${esc(report.status)}</span>`);
  if (budget.status) chips.push(`<span class="chip ${cls(budget.status)}">budget ${esc(budget.status)}</span>`);
  if (data.recipe_state) chips.push(`<span class="chip ${cls(data.recipe_state)}">recipe ${esc(data.recipe_state)}</span>`);
  if (data.server && data.server.fixture) chips.push('<span class="chip">fixture</span>');
  $("#status-chips").innerHTML = chips.join("");
}

function updateFooter() {
  const data = S.data || {};
  const version = (data.server && data.server.tool_version) || "1";
  const jobs = (data.jobs || []).length;
  $("#footer-meta").textContent = `locopt ${version} · ${jobs} job${jobs === 1 ? "" : "s"}`;
}

/* ------------------------------------------------------------------ */
/* Rendering                                                           */
/* ------------------------------------------------------------------ */

function render() {
  if (!S.data) return;
  updateChips();
  updateFooter();
  const map = {
    overview: renderOverview,
    candidates: renderCandidates,
    profiling: renderProfiling,
    agent: renderAgent,
    validation: renderValidation,
    runtime: renderRuntime,
    recipe: renderRecipe,
  };
  const fn = map[S.tab] || renderOverview;
  const root = $("#tab-" + S.tab);
  root.innerHTML = fn();
  if (S.tab === "profiling") setTimeout(() => drawFrameChart(), 30);
  if (S.tab === "candidates") setTimeout(() => paintViewer(), 30);
  if (S.tab === "overview") setTimeout(() => paintCuts(), 0);
}

function emptyState(title, detail, action = "") {
  return `<div class="card"><h2>${esc(title)}</h2><p class="muted">${esc(detail)}</p>${action}</div>`;
}

/* Overview ---------------------------------------------------------- */

function renderOverview() {
  const data = S.data || {};
  const report = data.report || {};
  const summary = data.summary || {};
  const s = summary.summary || {};
  const budget = report.budget || summary.budget || {};
  if (!data.report) return emptyState("No location report", "Run scan/profile or open a fixture session.");
  const summaryHtml = renderSummary();
  const mapHtml = renderCellMap(report);
  const budgetHtml = renderBudgets(report);
  const hotHtml = renderHotspots(report);
  const protectedRefs = collectProtected(report, data.candidates);
  return `
    ${summaryHtml}
    <div class="grid side" style="margin-top:14px">
      <div class="stack">
        <div class="card"><div class="card-head"><h2>Cell map</h2><span class="muted small">${(report.cells || []).length} cells</span></div>${mapHtml}</div>
        <div class="card"><h2>Budget</h2>${budgetHtml}</div>
      </div>
      <div class="stack">
        <div class="card"><h2>Hotspots</h2>${hotHtml}</div>
        <div class="card"><h2>Protected refs</h2>${protectedRefs}</div>
      </div>
    </div>`;
}

function renderSummary() {
  const summary = S.data.summary;
  if (!summary) {
    return emptyState("No simplification summary",
      "Evaluate a candidate to generate simplification_summary.json.");
  }
  const s = summary.summary || {};
  const before = s.before || {};
  const after = s.after || {};
  const delta = s.delta || {};
  const budgetStatus = (summary.budget || {}).status || "unknown";
  const away = `<svg width="0" height="0" style="position:absolute"></svg>`;
  return `
  <div class="card">
    <div class="card-head">
      <div>
        <h2>Simplification summary</h2>
        <p class="muted small">${esc(summary.location)} · candidate ${esc(summary.candidate_id)} · target ${esc((summary.budget || {}).target_fps)} FPS</p>
      </div>
      <div class="row">
        ${pill(`budget ${budgetStatus}`, budgetStatus)}
        <a class="btn small ghost" href="/api/summary/export?format=json" download>Export JSON</a>
        <a class="btn small ghost" href="/api/summary/export?format=md" download>Export Markdown</a>
      </div>
    </div>
    <div class="summary-head">
      <div class="summary-title">
        <div class="big">${num(s.cuts_total)} cuts · ${num(s.operations_total)} operations</div>
        <div class="sub">What changed, how much was cut, why, and what the AI said about it.</div>
        <div class="row" style="margin-top:4px">
          <span class="pill ${(s.protected_refs_touched === 0) ? "good" : "bad"}">protected refs touched: ${num(s.protected_refs_touched)}</span>
          <span class="pill info">visual error ${Number(s.visual_error || 0).toFixed(4)}</span>
        </div>
      </div>
      <div class="metric-tile"><span class="label">Triangles</span><div class="value">${num(after.triangles)}</div><div class="delta">${num(before.triangles)} → ${num(after.triangles)} (${pct(delta.triangles_pct)})</div></div>
      <div class="metric-tile"><span class="label">Draw calls</span><div class="value">${num(after.draw_calls)}</div><div class="delta">${num(before.draw_calls)} → ${num(after.draw_calls)} (${num(delta.draw_calls)})</div></div>
      <div class="metric-tile"><span class="label">Texture VRAM</span><div class="value">${bytes(after.texture_vram)}</div><div class="delta">${bytes(before.texture_vram)} → ${bytes(after.texture_vram)}</div></div>
    </div>
    <div class="before-after">
      <div class="ba-box"><h4>Before</h4><div class="mono">${num(before.triangles)} tris · ${num(before.draw_calls)} draws · ${bytes(before.texture_vram)} VRAM · ${num(before.lights)} lights</div><div class="muted small" style="margin-top:5px">estimated ${Number(s.estimated_fps_before || 0).toFixed(1)} FPS</div></div>
      <div class="ba-box"><h4>After</h4><div class="mono">${num(after.triangles)} tris · ${num(after.draw_calls)} draws · ${bytes(after.texture_vram)} VRAM · ${num(after.lights)} lights</div><div class="muted small" style="margin-top:5px">estimated ${Number(s.estimated_fps_after || 0).toFixed(1)} FPS</div></div>
    </div>
    <p class="small dim" style="margin-top:10px">AI comments are explanatory only; counts and validation are deterministic.</p>
  </div>
  <div class="grid side" style="margin-top:14px">
    <div class="card">
      <div class="card-head"><h2>Operation breakdown</h2><span class="muted small">${num(s.cuts_total)} cuts</span></div>
      ${renderOperationBreakdown(summary)}
    </div>
    <div class="card">
      <h2>AI commentary</h2>
      <p class="muted">${esc((summary.ai_commentary || {}).summary || "No AI narrative; deterministic comments are shown per cut.")}</p>
      <div class="row small" style="margin-top:8px">
        <span class="pill info">${esc(((summary.ai_commentary || {}).provider || {}).name || "deterministic")}</span>
        <span class="muted">${num((summary.ai_commentary || {}).comments_total)} comments</span>
        <span class="muted">${num((summary.ai_commentary || {}).comments_flagged_inconsistent)} flagged</span>
      </div>
    </div>
  </div>
  <div class="card" style="margin-top:14px">
    <div class="card-head"><h2>Cut table</h2><span class="muted small">click a row for evidence and renders</span></div>
    <div class="filters">
      <select id="filter-operation"><option value="">all operations</option>${filterOptions(summary, "operation")}</select>
      <select id="filter-source"><option value="">all sources</option><option value="ai">AI</option><option value="deterministic">deterministic</option></select>
      <select id="filter-status"><option value="">all statuses</option><option value="inconsistent">inconsistent only</option><option value="consistent">consistent only</option></select>
      <select id="filter-cell"><option value="">all cells</option>${cellFilterOptions(summary)}</select>
      <input id="filter-query" placeholder="search ref, model, reason…" value="${esc(S.cutFilter.query)}">
      <span class="muted small" id="cut-count"></span>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr>
          <th>Cut</th><th>Operation</th><th>Scope</th><th>Before → After</th><th>Δ</th><th>Reason</th><th>AI comment</th><th>Source</th><th class="num">Conf.</th><th>Evidence</th>
        </tr></thead>
        <tbody id="cut-body"></tbody>
      </table>
    </div>
  </div>`;
}

function filterOptions(summary, key) {
  const values = Object.keys((summary.summary || {}).by_operation || {}).sort();
  return values.map((value) => `<option value="${esc(value)}">${esc(value)}</option>`).join("");
}

function cellFilterOptions(summary) {
  const cells = new Set();
  (summary.cuts || []).forEach((cut) => { if (cut.scope && cut.scope.cell) cells.add(cut.scope.cell); });
  return Array.from(cells).sort().map((cell) => `<option value="${esc(cell)}">${esc(cell)}</option>`).join("");
}

function operationDeltas(summary) {
  const out = {};
  (summary.cuts || []).forEach((cut) => {
    const key = cut.operation || "unknown";
    out[key] = out[key] || { triangles: 0, draw_calls: 0, texture_vram: 0, lights: 0, actors: 0 };
    const d = cut.delta || {};
    for (const field of Object.keys(out[key])) out[key][field] += Number(d[field] || 0);
  });
  return out;
}

function renderOperationBreakdown(summary) {
  const by = (summary.summary || {}).by_operation || {};
  const deltas = operationDeltas(summary);
  const rows = Object.keys(by).sort().map((op) => {
    const d = deltas[op] || {};
    const parts = [];
    if (d.triangles) parts.push(`${d.triangles > 0 ? "+" : ""}${num(d.triangles)} tris`);
    if (d.draw_calls) parts.push(`${d.draw_calls > 0 ? "+" : ""}${num(d.draw_calls)} draws`);
    if (d.texture_vram) parts.push(`${d.texture_vram > 0 ? "+" : "-"}${bytes(Math.abs(d.texture_vram))} VRAM`);
    if (d.lights) parts.push(`${d.lights > 0 ? "+" : ""}${num(d.lights)} lights`);
    if (d.actors) parts.push(`${d.actors > 0 ? "+" : ""}${num(d.actors)} actors`);
    return `<div class="budget-row"><div class="top"><span class="mono">${esc(op)}</span><span class="muted">${num(by[op])} cuts</span></div><div class="small muted">${esc(parts.join(" · ") || "bookkeeping")}</div></div>`;
  });
  return `<div class="budget-list">${rows.join("") || '<p class="muted">No cuts.</p>'}</div>`;
}

function paintCuts() {
  const summary = S.data.summary;
  if (!summary) return;
  const filter = S.cutFilter;
  const body = $("#cut-body");
  if (!body) return;
  const cuts = (summary.cuts || []).filter((cut) => {
    if (filter.operation && cut.operation !== filter.operation) return false;
    if (filter.source && (cut.comment || {}).source !== filter.source) return false;
    if (filter.status && (cut.comment || {}).status !== filter.status) return false;
    if (filter.cell && (cut.scope || {}).cell !== filter.cell) return false;
    if (filter.query) {
      const hay = [cut.cut_id, cut.operation, cut.reason,
        (cut.scope || {}).ref, (cut.scope || {}).model, (cut.scope || {}).texture]
        .join(" ").toLowerCase();
      if (!hay.includes(filter.query.toLowerCase())) return false;
    }
    return true;
  });
  const count = $("#cut-count");
  if (count) count.textContent = `${cuts.length} of ${(summary.cuts || []).length}`;
  body.innerHTML = cuts.map((cut) => {
    const comment = cut.comment || {};
    const scope = cut.scope || {};
    const scopeText = scope.ref || scope.texture || scope.model || scope.cell || "—";
    return `<tr class="clickable" data-cut="${esc(cut.cut_id)}">
      <td class="mono nowrap">${esc(cut.cut_id)}</td>
      <td><span class="tag">${esc(cut.operation)}</span></td>
      <td class="mono">${esc(scopeText)}${scope.cell && scope.ref ? `<div class="dim">${esc(scope.cell)}</div>` : ""}</td>
      <td class="mono nowrap">${esc(beforeAfter(cut))}</td>
      <td class="mono nowrap">${esc(deltaText(cut.delta))}</td>
      <td class="clamp" title="${esc(cut.reason || "")}">${esc(cut.reason || "")}</td>
      <td class="clamp" title="${esc(comment.text || "")}">${esc((comment.text || "").slice(0, 120))}${(comment.text || "").length > 120 ? "…" : ""}<div>${pill(comment.status || "unchecked", comment.status === "inconsistent" ? "bad" : "good")}</div></td>
      <td><span class="tag ${comment.source === "ai" ? "ai" : "det"}">${esc(comment.source || "—")}</span></td>
      <td class="num">${comment.confidence != null ? Number(comment.confidence).toFixed(2) : "—"}</td>
      <td class="mono dim">${esc((cut.evidence || []).join(", "))}</td>
    </tr>`;
  }).join("") || `<tr><td colspan="10" class="muted">No cuts match the filter.</td></tr>`;
  $$("tr[data-cut]", body).forEach((row) => row.addEventListener("click", () => openCut(row.dataset.cut)));
}

function beforeAfter(cut) {
  const b = cut.before || {};
  const a = cut.after || {};
  if ("triangles" in b) return `${num(b.triangles)} → ${num(a.triangles)} tris`;
  if ("texture_vram" in b) return `${bytes(b.texture_vram)} → ${bytes(a.texture_vram)}`;
  if ("draw_calls" in b) return `${num(b.draw_calls)} → ${num(a.draw_calls)} draws`;
  if ("lights" in b) return `${num(b.lights)} → ${num(a.lights)} lights`;
  if ("actors" in b) return `${num(b.actors)} → ${num(a.actors)} actors`;
  return "—";
}

function deltaText(delta) {
  if (!delta) return "—";
  if (delta.triangles) return `${delta.triangles > 0 ? "+" : ""}${num(delta.triangles)} tris`;
  if (delta.texture_vram) return `${delta.texture_vram > 0 ? "+" : "-"}${bytes(Math.abs(delta.texture_vram))}`;
  if (delta.draw_calls) return `${delta.draw_calls > 0 ? "+" : ""}${num(delta.draw_calls)} draws`;
  if (delta.lights) return `${delta.lights > 0 ? "+" : ""}${num(delta.lights)} lights`;
  if (delta.actors) return `${delta.actors > 0 ? "+" : ""}${num(delta.actors)} actors`;
  return Object.entries(delta).filter(([key]) => !key.endsWith("_pct"))
    .map(([key, value]) => `${key} ${value > 0 ? "+" : ""}${num(value)}`).join(" · ") || "—";
}

function openCut(cutId) {
  const summary = S.data.summary || {};
  const cut = (summary.cuts || []).find((item) => item.cut_id === cutId);
  if (!cut) return;
  const comment = cut.comment || {};
  const scope = cut.scope || {};
  const renders = renderViewerBlock();
  $("#modal-title").textContent = `${cut.cut_id} · ${cut.operation}`;
  $("#modal-body").innerHTML = `
    <div class="grid two">
      <div class="card">
        <h3>Cut</h3>
        <p class="mono">${esc(scope.ref || scope.texture || scope.model || scope.cell || "—")}</p>
        <p class="muted small">${esc(scope.cell || "")}</p>
        <div class="before-after" style="margin-top:8px">
          <div class="ba-box"><h4>Before</h4><div class="mono">${esc(JSON.stringify(cut.before || {}))}</div></div>
          <div class="ba-box"><h4>After</h4><div class="mono">${esc(JSON.stringify(cut.after || {}))}</div></div>
        </div>
        <p class="muted small" style="margin-top:8px">${esc(cut.reason || "")}</p>
        <p class="mono dim small">${esc((cut.evidence || []).join(", "))}</p>
      </div>
      <div class="card">
        <h3>AI comment</h3>
        <p>${esc(comment.text || "No comment.")}</p>
        <div class="row small" style="margin-top:8px">
          ${pill(comment.source || "—", comment.source === "ai" ? "info" : "good")}
          ${pill(comment.status || "unchecked", comment.status === "inconsistent" ? "bad" : "good")}
          <span class="muted">confidence ${comment.confidence != null ? Number(comment.confidence).toFixed(2) : "—"}</span>
        </div>
        <p class="muted small" style="margin-top:8px">${esc(((comment.provider || {}).name) || "deterministic")} ${esc(((comment.provider || {}).model) || "")}</p>
        <p class="hash">prompt ${esc(shortHash(comment.prompt_hash))} · response ${esc(shortHash(comment.response_hash))}</p>
        <p class="small dim" style="margin-top:8px">AI comments are explanatory only; counts and validation are deterministic.</p>
      </div>
    </div>
    ${renders}`;
  showModal();
  paintViewer();
}

function renderViewerBlock() {
  const renders = (S.data && S.data.renders) || {};
  const views = Object.keys(renders);
  if (!views.length) return `<div class="card" style="margin-top:12px"><h3>Renders</h3><p class="muted small">No renders for this session. Import a hardware capture or build the fixture.</p></div>`;
  return `<div class="card" style="margin-top:12px"><h3>Before / after / diff</h3>${viewerMarkup()}</div>`;
}

function collectProtected(report, candidates) {
  const refs = new Set();
  (report.cells || []).forEach((cell) => (cell.protected_refs || []).forEach((ref) => refs.add(ref)));
  ((candidates || {}).protected_refs || []).forEach((ref) => refs.add(ref));
  if (!refs.size) return '<p class="muted">No protected refs recorded.</p>';
  return `<p class="mono">${Array.from(refs).sort().map(esc).join("<br>")}</p><p class="muted small">${refs.size} refs; never removable by a candidate.</p>`;
}

function renderCellMap(report) {
  const cells = report.cells || [];
  if (!cells.length) return '<p class="muted">No cells.</p>';
  const gx = cells.filter((cell) => cell.gx != null).map((cell) => Number(cell.gx));
  const gy = cells.filter((cell) => cell.gy != null).map((cell) => Number(cell.gy));
  if (!gx.length) {
    return `<div class="cell-map" style="--cols:1"><div class="cell-cell active"><span class="name">${esc(cells[0].edid)}</span><span class="tri">${num((cells[0].measured || {}).triangles)} tris</span></div></div>`;
  }
  const minX = Math.min(...gx), maxX = Math.max(...gx);
  const minY = Math.min(...gy), maxY = Math.max(...gy);
  const cols = maxX - minX + 1;
  const rows = maxY - minY + 1;
  const map = {};
  cells.forEach((cell) => { if (cell.gx != null) map[`${cell.gx},${cell.gy}`] = cell; });
  let html = `<div class="cell-map" style="--cols:${cols}">`;
  for (let y = maxY; y >= minY; y--) {
    for (let x = minX; x <= maxX; x++) {
      const cell = map[`${x},${y}`];
      if (!cell) { html += `<div class="cell-cell dim" title="empty"></div>`; continue; }
      const tri = Number((cell.measured || {}).triangles || 0);
      const shade = Math.min(0.55, tri / 120000);
      html += `<div class="cell-cell ${tri > 0 ? "active" : ""}" style="background:rgba(111,206,154,${shade})" title="${esc(cell.edid)} · ${num(tri)} tris · ${num((cell.measured || {}).draw_calls)} draws">
        <span class="name">${esc(cell.edid)}</span><span class="tri">${num(tri)} tris</span></div>`;
    }
  }
  return html + "</div>";
}

function budgetRow(label, measured, limit, format = "num") {
  const value = Number(measured || 0);
  const cap = Number(limit || 0);
  const ratio = cap > 0 ? value / cap : 0;
  const width = Math.max(0, Math.min(100, ratio * 100));
  const state = ratio > 1 ? "bad" : ratio > 0.8 ? "warn" : "";
  const fmt = format === "bytes" ? bytes : num;
  return `<div class="budget-row"><div class="top"><span>${esc(label)}</span><span class="mono">${fmt(value)} / ${fmt(cap)}</span></div><div class="bar ${state}"><span style="width:${width}%"></span></div></div>`;
}

function renderBudgets(report) {
  const m = report.measured || {};
  const b = report.budget || {};
  return `<div class="budget-list">
    ${budgetRow("Triangles", m.triangles, b.triangles)}
    ${budgetRow("Draw calls", m.draw_calls, b.draw_calls)}
    ${budgetRow("Texture VRAM", m.texture_vram, b.texture_vram, "bytes")}
    ${budgetRow("Streaming bytes", m.stream_bytes, b.stream_bytes, "bytes")}
    ${budgetRow("Actors", m.actors, b.actors)}
    ${budgetRow("Lights", m.lights, b.lights)}
  </div>`;
}

function renderHotspots(report) {
  const hotspots = report.hotspots || [];
  const recs = report.recommendations || [];
  if (!hotspots.length) return '<p class="muted">No hotspots at the current budget.</p>';
  const recHtml = recs.map((rec) => `<div class="budget-row"><div class="top"><span class="mono">${esc(rec.operation)}</span><span class="muted">${esc(JSON.stringify(rec.parameters || {}))}</span></div><div class="small muted">${esc(rec.reason || "")}</div></div>`).join("");
  return `<div class="row" style="margin-bottom:10px">${hotspots.map((h) => `<span class="pill warn">${esc(h)}</span>`).join("")}</div><div class="budget-list">${recHtml}</div>`;
}

/* Candidates -------------------------------------------------------- */

function renderCandidates() {
  const data = S.data || {};
  const result = data.candidates || {};
  const candidates = result.candidates || [];
  if (!candidates.length) return emptyState("No candidates", "Run candidates or open the fixture session.");
  const selected = data.selected_candidate;
  const cards = candidates.map((candidate) => {
    const metrics = candidate.metrics || {};
    const compliance = candidate.budget_compliance || {};
    const checked = S.compare.includes(candidate.candidate_id) ? "checked" : "";
    return `<div class="candidate-card ${candidate.candidate_id === selected ? "selected" : ""}">
      <div class="title"><strong>${esc(candidate.candidate_id)}</strong>${pill(candidate.status, candidate.status)}</div>
      <div class="muted small">${esc(candidate.name || "")} · ${num(candidate.cuts_total)} cuts</div>
      <div class="candidate-metrics">
        <div><span class="k">triangles</span><span class="v">${num(metrics.tris)}</span></div>
        <div><span class="k">draws</span><span class="v">${num(metrics.draws)}</span></div>
        <div><span class="k">VRAM</span><span class="v">${bytes(metrics.texture_vram)}</span></div>
        <div><span class="k">est. FPS</span><span class="v">${Number(metrics.estimated_fps || 0).toFixed(1)}</span></div>
        <div><span class="k">visual error</span><span class="v">${Number(metrics.visual_error || 0).toFixed(4)}</span></div>
        <div><span class="k">budget</span><span class="v">${esc(compliance.status || "—")}</span></div>
      </div>
      <div class="row">
        <button class="btn small primary" data-select="${esc(candidate.candidate_id)}">Select</button>
        <label class="inline"><input type="checkbox" data-compare="${esc(candidate.candidate_id)}" ${checked}> compare</label>
        <span class="muted small">${(candidate.by_operation ? Object.keys(candidate.by_operation).length : 0)} operations</span>
      </div>
    </div>`;
  }).join("");
  const compare = renderCompare();
  const viewer = Object.keys(data.renders || {}).length ? `<div class="card" style="margin-top:14px"><div class="card-head"><h2>Selected candidate renders</h2><span class="muted small">${esc(data.selected_candidate || "")}</span></div>${viewerMarkup()}</div>` : "";
  return `<div class="card"><div class="card-head"><h2>Candidates</h2><span class="muted small">${candidates.length} deterministic candidates · select 2–4 to compare</span></div>
    <div class="candidate-grid">${cards}</div></div>${compare}${viewer}`;
}

function renderCompare() {
  const candidates = ((S.data || {}).candidates || {}).candidates || [];
  const selected = S.compare.map((id) => candidates.find((c) => c.candidate_id === id)).filter(Boolean);
  if (selected.length < 2) return "";
  const rows = [
    ["triangles", (c) => num((c.metrics || {}).tris)],
    ["draws", (c) => num((c.metrics || {}).draws)],
    ["VRAM", (c) => bytes((c.metrics || {}).texture_vram)],
    ["est. FPS", (c) => Number((c.metrics || {}).estimated_fps || 0).toFixed(1)],
    ["visual error", (c) => Number((c.metrics || {}).visual_error || 0).toFixed(4)],
    ["cuts", (c) => num(c.cuts_total)],
    ["budget", (c) => (c.budget_compliance || {}).status || "—"],
    ["status", (c) => c.status],
  ];
  const head = selected.map((c) => `<th>${esc(c.candidate_id)}</th>`).join("");
  const body = rows.map(([label, fn]) => `<tr><td>${esc(label)}</td>${selected.map((c) => `<td>${esc(fn(c))}</td>`).join("")}</tr>`).join("");
  return `<div class="card" style="margin-top:14px"><div class="card-head"><h2>Compare</h2><button class="btn small ghost" id="compare-clear">clear</button></div><div class="table-wrap"><table class="compare-table"><thead><tr><th>metric</th>${head}</tr></thead><tbody>${body}</tbody></table></div></div>`;
}

function viewerMarkup() {
  const renders = (S.data || {}).renders || {};
  const views = Object.keys(renders);
  if (!views.length) return '<p class="muted">No renders.</p>';
  const view = views.includes(S.viewer.view) ? S.viewer.view : views[0];
  const v = renders[view] || {};
  const mode = S.viewer.mode;
  const slider = S.viewer.slider;
  const before = v.before ? `/api/artifacts/${v.before}` : "";
  const after = v.after ? `/api/artifacts/${v.after}` : "";
  const diff = v.diff ? `/api/artifacts/${v.diff}` : "";
  let stage = "";
  if (mode === "before") stage = `<img src="${before}" alt="before">`;
  else if (mode === "after") stage = `<img src="${after}" alt="after">`;
  else if (mode === "diff") stage = `<img src="${diff}" alt="diff">`;
  else stage = `<img src="${before}" alt="before"><img class="layer after" style="clip-path:inset(0 0 0 ${slider}%)" src="${after}" alt="after">`;
  return `<div class="viewer">
    <div class="viewer-toolbar">
      <select id="viewer-view">${views.map((name) => `<option value="${esc(name)}" ${name === view ? "selected" : ""}>${esc(name)}</option>`).join("")}</select>
      <select id="viewer-mode">
        <option value="slider" ${mode === "slider" ? "selected" : ""}>slider</option>
        <option value="before" ${mode === "before" ? "selected" : ""}>before</option>
        <option value="after" ${mode === "after" ? "selected" : ""}>after</option>
        <option value="diff" ${mode === "diff" ? "selected" : ""}>diff</option>
      </select>
      <input id="viewer-slider" type="range" min="0" max="100" value="${slider}" ${mode === "slider" ? "" : "disabled"} aria-label="compare slider">
      <span class="muted small">${esc(view)}</span>
    </div>
    <div class="viewer-stage" id="viewer-stage">${stage}</div>
    <p class="muted small">Fixture render · not a hardware capture. Red diff marks changed pixels.</p>
  </div>`;
}

function paintViewer() {
  const stage = $("#viewer-stage");
  if (!stage) return;
  // Stage markup already contains the layers; the slider updates the clip.
  const slider = $("#viewer-slider");
  if (slider) slider.addEventListener("input", (event) => {
    S.viewer.slider = Number(event.target.value);
    const layer = stage.querySelector(".layer.after");
    if (layer) layer.style.clipPath = `inset(0 0 0 ${S.viewer.slider}%)`;
  });
  const view = $("#viewer-view");
  if (view) view.addEventListener("change", (event) => { S.viewer.view = event.target.value; render(); });
  const mode = $("#viewer-mode");
  if (mode) mode.addEventListener("change", (event) => { S.viewer.mode = event.target.value; render(); });
}

/* Profiling --------------------------------------------------------- */

function renderProfiling() {
  const data = S.data || {};
  const snap = data.profiling;
  const history = data.profiling_history || [];
  if (!snap) {
    return emptyState("No profiling snapshot",
      "Import a hardware perf_report, an Azahar log or an events.log.",
      profilingImportForm());
  }
  const identity = snap.identity || {};
  const m = snap.measured || {};
  const budget = snap.budget || {};
  const frames = Array.isArray(snap.history) ? snap.history : [];
  const mode = identity.source || "unknown";
  const acceptance = mode === "hardware-offline" ? "eligible for acceptance" : "not an acceptance source";
  return `
  <div class="grid three">
    <div class="card"><h3>Frame time</h3><div class="value" style="font-size:26px">${Number(m.frame_ms || 0).toFixed(1)} ms</div><p class="muted small">budget ${Number(budget.frame_ms || 0).toFixed(1)} ms · ${esc(acceptance)}</p><div class="row" style="margin-top:8px">${pill(mode, mode === "hardware-offline" ? "good" : "warn")} ${pill((snap.validation || {}).status || "unknown", (snap.validation || {}).status)}</div></div>
    <div class="card"><h3>FPS</h3><div class="value" style="font-size:26px">${Number(m.fps || 0).toFixed(1)}</div><p class="muted small">1% low ${Number(m.fps_1pct_low || 0).toFixed(1)} · worst ${Number(m.worst_ms || 0).toFixed(1)} ms</p></div>
    <div class="card"><h3>Memory</h3><div class="value" style="font-size:20px">${bytes(m.linear_free)} linear free</div><p class="muted small">${bytes(m.vram_free)} VRAM free · ${bytes(m.texture_vram)} textures</p></div>
  </div>
  <div class="grid side" style="margin-top:14px">
    <div class="card"><div class="card-head"><h2>Frame time history</h2><span class="muted small">${frames.length} frames</span></div>
      <div class="chart-wrap"><canvas id="frame-chart"></canvas></div>
      <div class="legend"><span><span class="swatch" style="background:#7aa7d9"></span>frame ms</span><span><span class="swatch" style="background:#e0b45c"></span>budget</span><span><span class="swatch" style="background:#e07a6a"></span>worst</span></div>
    </div>
    <div class="stack">
      <div class="card"><h2>GPU / CPU</h2><div class="breakdown">
        ${breakdownLine("gpu", m.gpu_ms, Math.max(1, Number(m.frame_ms || 1)))}
        ${breakdownLine("cpu update", m.cpu_update_ms, Math.max(1, Number(m.frame_ms || 1)))}
        ${breakdownLine("physics", m.physics_ms, Math.max(1, Number(m.frame_ms || 1)))}
        ${breakdownLine("ai", m.ai_ms, Math.max(1, Number(m.frame_ms || 1)))}
        ${breakdownLine("stream", m.stream_ms, Math.max(1, Number(m.frame_ms || 1)))}
        ${breakdownLine("ui", (Number(m.ui_update_ms || 0) + Number(m.ui_draw_ms || 0)), Math.max(1, Number(m.frame_ms || 1)))}
      </div></div>
      <div class="card"><h2>Memory</h2><div class="budget-list">
        ${budgetRow("linear free", m.linear_free, 20971520, "bytes")}
        ${budgetRow("VRAM free", m.vram_free, 6291456, "bytes")}
        ${budgetRow("texture VRAM", m.texture_vram, budget.texture_vram || 4194304, "bytes")}
      </div><p class="muted small" style="margin-top:8px">streaming stalls: ${num(m.streaming_stalls)} · draws ${num(m.draws)} · tris ${num(m.tris)}</p></div>
    </div>
  </div>
  <div class="grid two" style="margin-top:14px">
    <div class="card"><h2>Import</h2>${profilingImportForm()}</div>
    <div class="card"><h2>History</h2><div class="table-wrap"><table><thead><tr><th>#</th><th>source</th><th class="num">ms</th><th class="num">fps</th><th class="num">1%</th><th>acceptance</th></tr></thead><tbody>
      ${history.map((entry) => `<tr><td>${num(entry.sequence)}</td><td>${esc(entry.source)}</td><td class="num">${Number(entry.frame_ms || 0).toFixed(1)}</td><td class="num">${Number(entry.fps || 0).toFixed(1)}</td><td class="num">${Number(entry.fps_1pct_low || 0).toFixed(1)}</td><td>${pill(entry.acceptance ? "yes" : "no", entry.acceptance ? "good" : "warn")}</td></tr>`).join("") || '<tr><td colspan="6" class="muted">No history.</td></tr>'}
    </tbody></table></div></div>
  </div>`;
}

function profilingImportForm() {
  return `<div class="stack">
    <input id="profile-path" placeholder="local path to perf_report.json / events.log / azahar.log">
    <div class="row">
      <select id="profile-source"><option>hardware-offline</option><option>azahar</option><option>estimated</option><option>live-dev</option></select>
      <button class="btn small primary" id="profile-import">Import</button>
    </div>
    <p class="muted small">The path stays local. Remote providers receive metrics and relative IDs only.</p>
  </div>`;
}

function breakdownLine(label, value, total) {
  const v = Number(value || 0);
  const width = Math.max(0, Math.min(100, (v / total) * 100));
  return `<div class="line"><span>${esc(label)}</span><div class="track"><span style="width:${width}%"></span></div><span class="mono">${v.toFixed(1)} ms</span></div>`;
}

function drawFrameChart() {
  const canvas = $("#frame-chart");
  const snap = (S.data || {}).profiling;
  if (!canvas || !snap) return;
  const frames = (snap.history || []).map((f) => Number(f.frame_ms || 0)).filter((v) => v > 0);
  const budget = Number(((snap.budget || {}).frame_ms) || 50);
  const width = canvas.clientWidth || 600;
  const height = 220;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#0a0e13";
  ctx.fillRect(0, 0, width, height);
  if (!frames.length) {
    ctx.fillStyle = "#8b97a8";
    ctx.fillText("No frame history", 12, 20);
    return;
  }
  const max = Math.max(budget * 1.4, ...frames) * 1.08;
  const pad = 8;
  const x = (i) => pad + (i / Math.max(1, frames.length - 1)) * (width - pad * 2);
  const y = (v) => height - pad - (v / max) * (height - pad * 2);
  // grid
  ctx.strokeStyle = "#1d2632";
  ctx.lineWidth = 1;
  for (let i = 1; i < 4; i++) {
    const gy = pad + (i / 4) * (height - pad * 2);
    ctx.beginPath(); ctx.moveTo(pad, gy); ctx.lineTo(width - pad, gy); ctx.stroke();
  }
  // budget
  ctx.strokeStyle = "#e0b45c";
  ctx.setLineDash([4, 4]);
  ctx.beginPath(); ctx.moveTo(pad, y(budget)); ctx.lineTo(width - pad, y(budget)); ctx.stroke();
  ctx.setLineDash([]);
  // frame line
  ctx.strokeStyle = "#7aa7d9";
  ctx.lineWidth = 1.4;
  ctx.beginPath();
  frames.forEach((value, index) => {
    if (index === 0) ctx.moveTo(x(index), y(value)); else ctx.lineTo(x(index), y(value));
  });
  ctx.stroke();
  // worst marker
  const worst = Math.max(...frames);
  ctx.fillStyle = "#e07a6a";
  ctx.beginPath(); ctx.arc(x(frames.indexOf(worst)), y(worst), 3, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#8b97a8";
  ctx.font = "11px ui-monospace, monospace";
  ctx.fillText("0", pad, height - 1);
  ctx.fillText(`${max.toFixed(0)} ms`, pad, 12);
}

/* Agent ------------------------------------------------------------- */

function renderAgent() {
  const data = S.data || {};
  const agent = data.agent || {};
  const timeline = agent.timeline || [];
  const decision = agent.decision || {};
  const provenance = {};
  const state = data.state;
  if (!timeline.length && !decision.decision) {
    return emptyState("No agent timeline", "Run the agent plan or open the fixture session.",
      '<button class="btn primary" id="agent-plan">Run agent plan</button>');
  }
  const steps = timeline.map((step) => `
    <div class="timeline-step">
      <div class="timeline-marker"><span class="dot ${esc(step.status || "pending")}"></span><span class="line-v"></span></div>
      <div class="timeline-body">
        <div class="head"><strong>${esc(step.title || step.id)}</strong>${pill(step.status || "pending", step.status)} ${step.provider ? `<span class="pill info">${esc((step.provider || {}).name || "")}/${esc((step.provider || {}).model || "")}</span>` : ""}${step.confidence != null ? `<span class="muted small">confidence ${Number(step.confidence).toFixed(2)}</span>` : ""}</div>
        <div class="detail">${esc(step.detail || "")}</div>
        ${step.rationale ? `<p class="small" style="margin-top:5px">${esc(step.rationale)}</p>` : ""}
        <div class="hash">in ${esc(shortHash(step.input_digest))} → out ${esc(shortHash(step.output_digest))}</div>
      </div>
    </div>`).join("");
  const history = (agent.history || []).slice().reverse();
  return `<div class="grid side">
    <div class="card"><div class="card-head"><h2>Agent timeline</h2><button class="btn small" id="agent-plan">Re-run agent</button></div><div class="timeline">${steps}</div></div>
    <div class="stack">
      <div class="card"><h2>Decision</h2>
        <div class="row">${pill(decision.decision || "pending", decision.validation ? decision.validation.status : "pending")}</div>
        <p style="margin-top:8px">${esc(decision.reasoning_summary || decision.reason || "No decision recorded.")}</p>
        <p class="muted small" style="margin-top:6px">${esc(((decision.provider || {}).name) || "—")} / ${esc(((decision.provider || {}).model) || "—")} · candidate ${esc(decision.candidate_id || "—")} · confidence ${decision.confidence != null ? Number(decision.confidence).toFixed(2) : "—"}</p>
        <p class="hash">prompt ${esc(shortHash(decision.prompt_hash))} · response ${esc(shortHash(decision.response_hash))}</p>
        <div class="row" style="margin-top:10px">
          <button class="btn primary small" id="approve">Approve</button>
          <button class="btn danger small" id="reject">Reject</button>
          <button class="btn small" id="request-review">Request review</button>
        </div>
      </div>
      <div class="card"><h2>History</h2><div class="stack">${history.map((item) => `<div class="small"><span class="tag">${esc(item.kind || "decision")}</span> ${esc(item.decision || item.status || "")} <span class="muted">${esc(item.candidate_id || "")}</span></div>`).join("") || '<p class="muted">No history.</p>'}</div></div>
      <div class="card"><h2>Provenance</h2><p class="muted small">Recorded in agent/provenance.json. API keys never reach the browser.</p></div>
    </div>
  </div>`;
}

/* Validation -------------------------------------------------------- */

function renderValidation() {
  const data = S.data || {};
  const validation = data.validation;
  if (!validation) return emptyState("No validation", "Evaluate a candidate to validate it.");
  const checks = validation.checks || [];
  const rows = checks.map((check) => `<div class="check-row">
    <span class="check-icon ${esc(check.status)}">${check.status === "passed" ? "✓" : "✗"}</span>
    <div><strong>${esc(check.id)}</strong><div class="check-detail">${esc(check.detail)}</div></div>
    <span class="tag ${check.hard ? "bad" : ""}">${check.hard ? "hard" : "soft"}</span>
  </div>`).join("");
  return `<div class="grid side">
    <div class="card"><div class="card-head"><h2>Validation</h2>${pill(validation.status, validation.status)}</div>
      <div class="row" style="margin-bottom:10px">${(validation.passed || []).length} passed · ${(validation.failed || []).length} failed · ${pill(`recipe ${data.recipe_state || "pending"}`, data.recipe_state)}</div>
      ${rows}
    </div>
    <div class="stack">
      <div class="card"><h2>Sign-off</h2>
        <p class="muted small">Approval is a separate, explicit transition. It never changes validation.</p>
        <div class="row" style="margin-top:10px">
          <button class="btn primary small" id="approve">Approve recipe</button>
          <button class="btn danger small" id="reject">Reject</button>
        </div>
        <p class="small" style="margin-top:10px">approval: <strong>${esc(data.approval || "pending")}</strong>${data.rejected_reason ? ` · ${esc(data.rejected_reason)}` : ""}</p>
      </div>
      <div class="card"><h2>Protected refs</h2><p class="muted small">${num((data.summary || {}).summary ? data.summary.summary.protected_refs_touched : 0)} touched. The validator fails the candidate if any protected ref appears in a cut.</p></div>
      <div class="card"><h2>Artifacts</h2><p class="mono small">${esc(((data.files || {}).validation) || "")}</p><a class="btn small ghost" href="/api/artifacts/${esc(((data.files || {}).validation) || "")}">open validation.json</a></div>
    </div>
  </div>`;
}

/* Runtime ----------------------------------------------------------- */

function renderRuntime() {
  const data = S.data || {};
  const snap = data.profiling || {};
  const identity = snap.identity || {};
  const measured = snap.measured || {};
  const files = data.files || {};
  const verification = data.verification || {};
  const history = data.profiling_history || [];
  const hardware = history.find((entry) => entry.source === "hardware-offline");
  const estimated = history.find((entry) => entry.source === "estimated");
  return `<div class="grid three">
    <div class="card"><h3>Build</h3><p class="mono">${esc(identity.build_id || "—")}</p><p class="muted small">baseline ${esc(identity.baseline_id || "—")}</p></div>
    <div class="card"><h3>Mode</h3><div class="row">${pill(identity.source || "unknown", identity.source === "hardware-offline" ? "good" : "warn")}</div><p class="muted small" style="margin-top:6px">${esc(identity.console || "")} · ${esc(identity.cpu_mode || "")}</p></div>
    <div class="card"><h3>Pack</h3><p class="mono small">${esc(files.runtime_index || "—")}</p><p class="muted small">verify: ${esc(verification.status || "not run")}</p></div>
  </div>
  <div class="grid two" style="margin-top:14px">
    <div class="card"><div class="card-head"><h2>Hardware vs estimate</h2><span class="muted small">never mixed in acceptance</span></div>
      <div class="table-wrap"><table><thead><tr><th>metric</th><th class="num">hardware</th><th class="num">estimated</th></tr></thead><tbody>
        <tr><td>frame ms</td><td class="num">${hardware ? Number(hardware.frame_ms || 0).toFixed(1) : "—"}</td><td class="num">${estimated ? Number(estimated.frame_ms || 0).toFixed(1) : "—"}</td></tr>
        <tr><td>fps</td><td class="num">${hardware ? Number(hardware.fps || 0).toFixed(1) : "—"}</td><td class="num">${estimated ? Number(estimated.fps || 0).toFixed(1) : "—"}</td></tr>
        <tr><td>1% low</td><td class="num">${hardware ? Number(hardware.fps_1pct_low || 0).toFixed(1) : "—"}</td><td class="num">—</td></tr>
        <tr><td>worst ms</td><td class="num">${hardware ? Number(hardware.worst_ms || 0).toFixed(1) : "—"}</td><td class="num">—</td></tr>
      </tbody></table></div>
      <p class="muted small" style="margin-top:8px">measured ${Number(measured.frame_ms || 0).toFixed(1)} ms · ${Number(measured.fps || 0).toFixed(1)} FPS · stalls ${num(measured.streaming_stalls)}</p>
    </div>
    <div class="card"><h2>Actions</h2>
      <div class="row" style="margin-bottom:10px">
        <button class="btn primary small" id="apply-pack">Apply pack</button>
        <button class="btn small" id="verify-pack">Verify</button>
        <button class="btn danger small" id="rollback-pack">Rollback</button>
      </div>
      ${profilingImportForm()}
      <p class="muted small" style="margin-top:8px">F3M/G5M payloads are produced by ce-convert; locopt assembles the pack and never invents binary assets.</p>
    </div>
  </div>
  <div class="card" style="margin-top:14px"><h2>Imported logs</h2>
    <div class="table-wrap"><table><thead><tr><th>#</th><th>source</th><th>location</th><th class="num">ms</th><th class="num">fps</th><th>acceptance</th></tr></thead><tbody>
      ${history.map((entry) => `<tr><td>${num(entry.sequence)}</td><td>${esc(entry.source)}</td><td>${esc(entry.location)}</td><td class="num">${Number(entry.frame_ms || 0).toFixed(1)}</td><td class="num">${Number(entry.fps || 0).toFixed(1)}</td><td>${pill(entry.acceptance ? "yes" : "no", entry.acceptance ? "good" : "warn")}</td></tr>`).join("") || '<tr><td colspan="6" class="muted">No imports.</td></tr>'}
    </tbody></table></div>
  </div>`;
}

/* Recipe ------------------------------------------------------------ */

function renderRecipe() {
  const data = S.data || {};
  const files = data.files || {};
  if (!files.recipe) return emptyState("No recipe", "Evaluate a candidate to write a location recipe.");
  return `<div class="grid two">
    <div class="card"><div class="card-head"><h2>Location recipe</h2><a class="btn small ghost" href="/api/artifacts/${esc(files.recipe)}" download>download</a></div>
      <pre id="recipe-json" class="mono" style="white-space:pre-wrap;max-height:520px;overflow:auto">loading…</pre>
    </div>
    <div class="stack">
      <div class="card"><h2>Operation diff</h2><pre id="recipe-diff" class="mono" style="white-space:pre-wrap">loading…</pre></div>
      <div class="card"><h2>Build command</h2>
        <pre class="mono" style="white-space:pre-wrap" id="build-command">py -3.13 tools/converter/ce_convert.py build "&lt;Data&gt;" --recipes &lt;recipe-pack&gt; --out build</pre>
        <button class="btn small" id="copy-command">Copy command</button>
      </div>
      <div class="card"><h2>Validation guarantees</h2><ul class="muted small" style="margin:0;padding-left:18px">
        <li>source ESM/BSA/NIF/DDS are never modified</li>
        <li>recipe source hashes must match the scanned graph</li>
        <li>protected refs, doors, collision and navmesh stay intact</li>
        <li>apply writes a separate tree; verify re-applies and compares hashes</li>
      </ul></div>
      <div class="card"><h2>Export</h2><a class="btn small ghost" href="/api/summary/export?format=json" download>summary JSON</a> <a class="btn small ghost" href="/api/summary/export?format=md" download>summary Markdown</a></div>
    </div>
  </div>`;
}

async function loadRecipe() {
  const data = S.data || {};
  const path = ((data.files || {}).recipe) || "";
  if (!path) return;
  try {
    const response = await fetch(`/api/artifacts/${path}`);
    const recipe = await response.json();
    const pre = $("#recipe-json");
    if (pre) pre.textContent = JSON.stringify(recipe, null, 2);
    const diff = $("#recipe-diff");
    if (diff) {
      const operations = recipe.operations || [];
      diff.textContent = operations.length
        ? operations.map((op) => `+ ${op.type}  ${JSON.stringify(op.parameters || {})}`).join("\n")
        : "no operations (baseline preserved)";
    }
    const cmd = $("#build-command");
    if (cmd) {
      const pack = ((data.files || {}).pack) || "build/locopt-pack";
      cmd.textContent = `py -3.13 tools/converter/ce_convert.py build "<Data>" --recipes "${pack}" --out build`;
    }
  } catch (err) {
    const pre = $("#recipe-json");
    if (pre) pre.textContent = `error: ${err.message}`;
  }
}

/* ------------------------------------------------------------------ */
/* Actions                                                            */
/* ------------------------------------------------------------------ */

async function postJob(path, body = {}, label = "") {
  try {
    setError("");
    const result = await api(path, { method: "POST", body });
    appendLog({ level: "info", message: `${label || path} → job ${result.job_id}` });
    watchJob(result.job_id);
    return result;
  } catch (err) {
    setError(`${label || path} failed: ${err.message}`);
    return null;
  }
}

async function watchJob(jobId) {
  if (!jobId) return;
  for (let i = 0; i < 600; i++) {
    try {
      const job = await api(`/api/jobs/${jobId}`);
      (job.logs || []).forEach((entry) => appendLog({ ...entry, job: job.id }));
      S.jobs[job.id] = job;
      if (["done", "failed", "cancelled"].includes(job.status)) {
        appendLog({ level: job.status === "failed" ? "error" : "info", message: `${job.kind} ${job.status}` });
        await refresh({ quiet: true });
        return job;
      }
    } catch (err) {
      appendLog({ level: "error", message: err.message });
      return null;
    }
    await new Promise((resolve) => setTimeout(resolve, 350));
  }
  return null;
}

async function selectCandidate(id) {
  await postJob(`/api/candidates/${id}/select`, {}, `select ${id}`);
}

async function approve() {
  try {
    const result = await api("/api/recipe/approve", { method: "POST", body: { actor: "human" } });
    appendLog({ level: "info", message: `recipe ${result.status}` });
    await refresh({ quiet: true });
  } catch (err) { setError(err.message); }
}

async function reject() {
  const reason = window.prompt("Reject reason", "visual regression");
  if (reason === null) return;
  try {
    const result = await api("/api/recipe/reject", { method: "POST", body: { actor: "human", reason } });
    appendLog({ level: "warning", message: `recipe ${result.status}: ${reason}` });
    await refresh({ quiet: true });
  } catch (err) { setError(err.message); }
}

async function requestReview() {
  try {
    const result = await api("/api/agent/decision", { method: "POST", body: { decision: "request_review", reason: "human requested review" } });
    appendLog({ level: "info", message: `agent ${result.decision}` });
    await refresh({ quiet: true });
  } catch (err) { setError(err.message); }
}

async function runAgentPlan() {
  await postJob("/api/agent/plan", { refresh: true }, "agent plan");
}

async function importProfiling() {
  const path = ($("#profile-path") || {}).value || "";
  const source = ($("#profile-source") || {}).value || "hardware-offline";
  if (!path) { setError("profiling path is required"); return; }
  try {
    const result = await api("/api/profiling/import", { method: "POST", body: { path, source } });
    appendLog({ level: "info", message: `imported profiling ${result.sha256 ? result.sha256.slice(0, 12) : ""}` });
    await refresh({ quiet: true });
  } catch (err) { setError(`import failed: ${err.message}`); }
}

/* ------------------------------------------------------------------ */
/* Logs and modal                                                     */
/* ------------------------------------------------------------------ */

function appendLog(entry) {
  const line = {
    seq: entry.seq || S.logs.length + 1,
    level: entry.level || "info",
    message: entry.message || "",
    job: entry.job || "",
  };
  S.logs.push(line);
  if (S.logs.length > 900) S.logs = S.logs.slice(-600);
  paintLogs();
}

function paintLogs() {
  const box = $("#log-lines");
  if (!box) return;
  const filter = S.logFilter.toLowerCase();
  const lines = S.logs.filter((line) => !filter || line.message.toLowerCase().includes(filter));
  box.innerHTML = lines.map((line) => `<div class="log-line ${esc(line.level)}"><span class="seq">${esc(line.seq)}</span>${esc(line.message)}</div>`).join("");
  if (($("#log-autoscroll") || {}).checked) box.scrollTop = box.scrollHeight;
}

function showModal() { $("#modal").classList.remove("hidden"); }
function hideModal() { $("#modal").classList.add("hidden"); }

function connectEvents() {
  try {
    const source = new EventSource("/api/events");
    source.addEventListener("log", (event) => {
      try { appendLog(JSON.parse(event.data)); } catch (_) {}
    });
    source.onerror = () => { /* browser retries */ };
  } catch (_) {}
}

/* ------------------------------------------------------------------ */
/* Bindings                                                           */
/* ------------------------------------------------------------------ */

function bindStatic() {
  $("#refresh").addEventListener("click", () => refresh());
  $("#toggle-logs").addEventListener("click", () => $("#log-panel").classList.toggle("collapsed"));
  $("#log-filter").addEventListener("input", (event) => { S.logFilter = event.target.value; paintLogs(); });
  $("#log-clear").addEventListener("click", () => { S.logs = []; paintLogs(); });
  $("#modal-close").addEventListener("click", hideModal);
  $("#modal").addEventListener("click", (event) => { if (event.target.id === "modal") hideModal(); });
  $$("#tabs .tab").forEach((button) => button.addEventListener("click", () => switchTab(button.dataset.tab)));
  document.addEventListener("keydown", (event) => {
    if (event.target.matches("input, textarea, select")) return;
    if (event.key === "r" || event.key === "R") { refresh(); }
    if (event.key === "c" || event.key === "C") { switchTab("candidates"); }
    if (event.key === "p" || event.key === "P") { switchTab("profiling"); }
    if (event.key === "a" || event.key === "A") { switchTab("agent"); }
    if (event.key === "1") { switchTab("overview"); }
    if (event.key === "Escape") { hideModal(); }
  });
}

function switchTab(tab) {
  S.tab = tab;
  $$("#tabs .tab").forEach((button) => button.classList.toggle("active", button.dataset.tab === tab));
  $$("#main .panel").forEach((panel) => panel.classList.toggle("active", panel.id === "tab-" + tab));
  render();
  if (tab === "recipe") setTimeout(loadRecipe, 10);
}

function bindDynamic() {
  // Summary filters.
  const bindFilter = (id, key) => {
    const element = $(id);
    if (!element) return;
    element.value = S.cutFilter[key] || "";
    element.addEventListener("change", () => { S.cutFilter[key] = element.value; paintCuts(); });
  };
  bindFilter("#filter-operation", "operation");
  bindFilter("#filter-source", "source");
  bindFilter("#filter-status", "status");
  bindFilter("#filter-cell", "cell");
  const query = $("#filter-query");
  if (query) query.addEventListener("input", () => { S.cutFilter.query = query.value; paintCuts(); });

  $$("button[data-select]").forEach((button) => button.addEventListener("click", () => selectCandidate(button.dataset.select)));
  $$("input[data-compare]").forEach((input) => input.addEventListener("change", () => {
    const id = input.dataset.compare;
    if (input.checked) {
      if (!S.compare.includes(id)) S.compare.push(id);
      if (S.compare.length > 4) S.compare.shift();
    } else {
      S.compare = S.compare.filter((value) => value !== id);
    }
    render();
  }));
  const clear = $("#compare-clear");
  if (clear) clear.addEventListener("click", () => { S.compare = []; render(); });

  const plan = $("#agent-plan");
  if (plan) plan.addEventListener("click", runAgentPlan);
  const approveButton = $("#approve");
  if (approveButton) approveButton.addEventListener("click", approve);
  const rejectButton = $("#reject");
  if (rejectButton) rejectButton.addEventListener("click", reject);
  const reviewButton = $("#request-review");
  if (reviewButton) reviewButton.addEventListener("click", requestReview);

  const importButton = $("#profile-import");
  if (importButton) importButton.addEventListener("click", importProfiling);
  const applyButton = $("#apply-pack");
  if (applyButton) applyButton.addEventListener("click", () => postJob("/api/apply", {}, "apply"));
  const verifyButton = $("#verify-pack");
  if (verifyButton) verifyButton.addEventListener("click", () => postJob("/api/verify", {}, "verify"));
  const rollbackButton = $("#rollback-pack");
  if (rollbackButton) rollbackButton.addEventListener("click", () => postJob("/api/rollback", {}, "rollback"));
  const copy = $("#copy-command");
  if (copy) copy.addEventListener("click", async () => {
    const text = ($("#build-command") || {}).textContent || "";
    try { await navigator.clipboard.writeText(text); appendLog({ level: "info", message: "build command copied" }); } catch (err) { setError("clipboard unavailable"); }
  });
}

/* ------------------------------------------------------------------ */
/* Boot                                                               */
/* ------------------------------------------------------------------ */

async function boot() {
  bindStatic();
  connectEvents();
  await refresh();
  bindDynamic();
  // Re-bind dynamic handlers after every render.
  const originalRender = render;
  window._render = originalRender;
  setInterval(async () => {
    if (!S.data) return;
    try {
      const jobs = await api("/api/jobs");
      const active = (jobs.jobs || []).filter((job) => ["queued", "running"].includes(job.status));
      if (active.length) {
        for (const job of active) {
          const detail = await api(`/api/jobs/${job.id}`);
          (detail.logs || []).forEach((entry) => {
            if (!S.logs.some((line) => line.job === detail.id && line.seq === entry.seq)) {
              appendLog({ ...entry, job: detail.id });
            }
          });
        }
      }
    } catch (_) {}
  }, 1200);
}

// Wrap render so dynamic handlers are rebound and recipe JSON loads.
const _render = render;
render = function () {
  _render();
  bindDynamic();
  if (S.tab === "recipe") setTimeout(loadRecipe, 10);
};

boot();
