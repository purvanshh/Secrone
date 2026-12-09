const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const hm = (iso) => (iso || "").slice(11, 16);
const spanText = (a, b) => (a && b && (new Date(b) - new Date(a)) < 60000)
  ? `${(a || "").slice(11, 19)} to ${(b || "").slice(11, 19)}` : `${hm(a)}–${hm(b)}`;
const hms = (iso) => ((iso || "").slice(17, 19) === "00" ? hm(iso) : (iso || "").slice(11, 19));
const SOURCE_LABEL = { video: "Real video", sim: "Simulated", custom: "Custom" };
const api = async (path, opts) => {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
};

const state = { runId: null, runs: [], chat: {}, zones: {}, alertFrames: new Set() };
const SEV_RANK = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
const SUGGEST = {
  default: ["What objects were in the video?", "Show all truck events", "Which vehicles came more than once?", "What alerts need attention?", "What happened after 23:00?"],
};

async function init() {
  const [health, cfg, scen] = await Promise.all([api("/api/health"), api("/api/config"), api("/api/scenarios")]);
  state.zones = cfg.zones;
  const b = $("#llmBadge");
  b.textContent = health.llm ? `● LLM live · ${cfg.models.agent}` : "○ Offline mode (no API key)";
  b.classList.toggle("on", health.llm);
  $("#zoneList").innerHTML = Object.keys(cfg.zones).map((z) => `<code>${z}</code>`).join(", ");
  const pick = $("#scenarioPick");
  pick.innerHTML = `<option value="">(blank)</option>` + scen.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
  pick.onchange = () => { const s = scen.find((x) => x.id === pick.value); $("#customScript").value = s ? s.script : ""; };
  $("#customScript").value = "00:01 | main_gate | Person in red jacket standing near the main gate\n00:02 | main_gate | Person in red jacket pacing at the gate\n00:04 | main_gate | Person in red jacket still at the main gate | battery_pct=22\n00:06 | perimeter_east | Person in red jacket climbing the east fence";
  await loadRuns();
  const fromHash = location.hash.slice(1);
  selectRun(state.runs.find((r) => r.run_id === fromHash) ? fromHash : state.runs[0]?.run_id);
}

async function loadRuns() {
  state.runs = await api("/api/runs");
  $("#runTabs").innerHTML = state.runs.map((r) =>
    `<button class="run-tab" data-run="${r.run_id}"><span class="dot ${r.source}"></span>${esc(r.name)}</button>`).join("");
  document.querySelectorAll(".run-tab").forEach((b) => (b.onclick = () => selectRun(b.dataset.run)));
}

async function selectRun(runId) {
  if (!runId) return;
  state.runId = runId;
  location.hash = runId;
  document.querySelectorAll(".run-tab").forEach((b) => b.classList.toggle("active", b.dataset.run === runId));
  const [run, frames, alerts, entities, logs] = await Promise.all([
    api(`/api/runs/${runId}`), api(`/api/runs/${runId}/frames`), api(`/api/runs/${runId}/alerts`),
    api(`/api/runs/${runId}/entities`), api(`/api/runs/${runId}/logs`),
  ]);
  const visitors = entities.filter((e) => !e.fixture);
  state.nVeh = visitors.filter((e) => e.obj_type === "vehicle").length;
  state.nPpl = visitors.filter((e) => e.obj_type === "person").length;
  state.tracked = state.nVeh + state.nPpl;
  renderSummary(run, alerts);
  state.alertFrames = new Set(alerts.map((a) => a.frame_id));
  renderAlerts(alerts);
  $("#timeline").innerHTML = frames.map(frameHTML).join("") || `<div class="empty">No frames</div>`;
  renderLogs(logs);
  renderEntities(entities);
  renderChat();
  $("#queryResults").innerHTML = ""; $("#queryMeta").textContent = "";
}

function renderSummary(run, alerts) {
  const s = run.stats || {};
  $("#runSource").textContent = { video: "Real video · VLM captions", sim: "Simulated feed · scripted scenario", custom: "Custom feed",
     mixed: "Mixed feed · simulated day + real video window" }[run.source] || run.source;
  $("#runName").textContent = run.name;
  $("#runDesc").textContent = run.description || "";
  $("#summaryText").textContent = run.summary || "";
  $("#summarySrc").textContent = run.summary_source === "llm" ? "AI summary" : "auto summary";
  const sev = s.alerts_by_severity || {};
  const tiles = [
    [s.frames ?? 0, "frames indexed"],
    [spanText(s.start, s.end), "time span"],
    [state.tracked ?? 0, `tracked (${state.nVeh ?? 0} veh · ${state.nPpl ?? 0} ppl)`],
    [s.alerts ?? 0, "alerts"],
    [(sev.critical || 0) + (sev.high || 0), "critical / high"],
    [(s.zones || []).length, "zones covered"],
  ];
  $("#kpis").innerHTML = tiles.map(([v, l]) => `<div class="kpi"><div class="v">${esc(v)}</div><div class="l">${esc(l)}</div></div>`).join("");
}

function renderAlerts(alerts) {
  const sorted = [...alerts].sort((a, b) => SEV_RANK[a.severity] - SEV_RANK[b.severity] || a.ts.localeCompare(b.ts));
  $("#alertCount").textContent = `${alerts.length} raised`;
  $("#alerts").innerHTML = sorted.map((a) => `
    <div class="alert ${a.severity}" data-frame="${a.frame_id}">
      <div class="row"><span><span class="sev ${a.severity}">${a.severity}</span> · ${a.category} · ${a.rule_id}</span><span class="mono">${hm(a.ts)}</span></div>
      <div class="msg">${esc(a.message)}</div>
      <div class="rec">→ ${esc(a.recommendation)}<span class="src">${a.recommendation_source === "llm" ? "AI" : "playbook"}</span></div>
    </div>`).join("") || `<div class="empty">No alerts: nothing crossed a rule threshold.</div>`;
  document.querySelectorAll(".alert").forEach((el) => (el.onclick = () => jumpToFrame(+el.dataset.frame)));
}

function frameHTML(f) {
  const t = f.battery_pct, w = f.wind_mps;
  const dets = f.detections || [];
  const chips = dets.filter((d) => !d.fixture).map((d) =>
    `<span class="chip ${d.obj_type}">${esc(d.label)}${d.action ? " · " + esc(d.action) : ""} <span class="eid">${d.entity_id || ""}</span></span>`).join("")
    + dets.filter((d) => d.fixture).map((d) =>
    `<span class="chip fixture" title="background fixture">${esc(d.label)} · background</span>`).join("");
  const zl = state.zones[f.zone]?.label || f.zone;
  return `<div class="frame ${state.alertFrames.has(f.frame_id) ? "has-alert" : ""}" id="frame-${f.frame_id}">
    <div class="t">${hms(f.ts)}<small>#${f.frame_id}</small><span class="srcbadge ${esc(f.source || "")}">${esc(SOURCE_LABEL[f.source] || f.source || "")}</span>${f.synthetic_note ? `<span class="srcbadge note" title="${esc(f.synthetic_note)}">modified</span>` : ""}</div>
    <div><div class="cap"><span class="zone">${esc(zl)}</span>${esc(f.caption)}</div>${f.synthetic_note ? `<div class="small muted">⚠ ${esc(f.synthetic_note)}</div>` : ""}<div class="chips">${chips}</div>
      ${f.image_path ? `<img loading="lazy" src="/${esc(f.image_path)}" alt="frame ${f.frame_id}">` : ""}</div>
    <div class="tele"><span class="${t <= 15 ? "bad" : t <= 25 ? "warn" : ""}">🔋${Math.round(t)}%</span><br>
      <span class="${w >= 14 ? "bad" : w >= 10 ? "warn" : ""}">💨${w.toFixed(1)} m/s</span><br>
      <span class="${f.gps_ok ? "" : "bad"}">${f.gps_ok ? "GPS ok" : "GPS LOST"}</span> · ${Math.round(f.alt_m)}m</div>
  </div>`;
}

function jumpToFrame(id) {
  switchTab("timeline");
  const el = $(`#frame-${id}`);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.add("flash");
  setTimeout(() => el.classList.remove("flash"), 1800);
}

function renderLogs(logs) {
  $("#logs").innerHTML = logs.map((l) => `<div><span class="k">[${l.kind}]</span>${esc(l.message)}</div>`).join("") || `<div class="empty">No log events</div>`;
}

function renderEntities(ents) {
  const icon = { vehicle: "🚙", person: "🧍", animal: "🐕", object: "🎒" };
  const rank = { vehicle: 0, person: 1, animal: 2, object: 3 };
  const tracked = ents.filter((e) => !e.fixture)
    .sort((a, b) => rank[a.obj_type] - rank[b.obj_type] || a.first_seen.localeCompare(b.first_seen));
  const fixtures = ents.filter((e) => e.fixture);
  const card = (e) => `
    <div class="entity" data-eid="${e.entity_id}">
      <div class="name">${icon[e.obj_type] || ""} ${esc(e.label[0].toUpperCase() + e.label.slice(1))} <span class="eid">${e.entity_id}</span></div>
      <div class="visits"><span class="big">${e.visit_count}</span> visit${e.visit_count === 1 ? "" : "s"}: ${e.visits.map((v) => hm(v.start)).join(", ")}</div>
      <div class="meta">${e.sightings} sightings · ${hm(e.first_seen)}–${hm(e.last_seen)}${e.status && e.status !== "present" ? ` · ${esc(e.status)}` : ""}${!e.fixture && e.ambiguous_matches ? ` · ⚠ ${e.ambiguous_matches} ambiguous match` : ""}</div>
    </div>`;
  $("#entities").innerHTML = (tracked.map(card).join("") || `<div class="empty">No vehicles or people tracked</div>`)
    + (fixtures.length ? `<details class="fixtures"><summary>Background fixtures (${fixtures.length})</summary>
        <div class="small muted">${fixtures.map((e) => `${esc(e.label)} <span class="eid">${e.entity_id}</span>`).join(" · ")}</div></details>` : "");
  document.querySelectorAll(".entity").forEach((el) => (el.onclick = () => askAgent(`Give me the full history of ${el.dataset.eid}.`)));
}

// ---------------------------------------------------------------- tabs
function switchTab(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".tab-body").forEach((b) => b.classList.toggle("hidden", b.id !== `tab-${name}`));
  if (name === "eval") renderEval();
}
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => switchTab(t.dataset.tab)));

// ---------------------------------------------------------------- query index
$("#queryForm").onsubmit = async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const p = new URLSearchParams([...fd].filter(([, v]) => v));
  let frames;
  if (p.has("obj_type") || p.has("subtype") || p.has("color")) {
    const dets = await api(`/api/runs/${state.runId}/detections?${p}`);
    const start = fd.get("start"), end = fd.get("end");
    const keep = dets.filter((d) => (!start || hm(d.ts) >= start) && (!end || hm(d.ts) <= end));
    const ids = new Set(keep.map((d) => d.frame_id));
    const all = await api(`/api/runs/${state.runId}/frames`);
    frames = all.filter((f) => ids.has(f.frame_id));
    $("#queryMeta").textContent = `${keep.length} detections in ${frames.length} frames · GET /api/runs/${state.runId}/detections?${p}`;
  } else {
    frames = await api(`/api/runs/${state.runId}/frames?${p}`);
    $("#queryMeta").textContent = `${frames.length} frames · GET /api/runs/${state.runId}/frames?${p}`;
  }
  $("#queryResults").innerHTML = frames.map(frameHTML).join("") || `<div class="empty">No matching frames</div>`;
};
$("#searchForm").onsubmit = async (e) => {
  e.preventDefault();
  const q = new FormData(e.target).get("q");
  if (!q) return;
  const rows = await api(`/api/runs/${state.runId}/search?q=${encodeURIComponent(q)}`);
  $("#queryMeta").textContent = `${rows.length} frames ranked by BM25 (SQLite FTS5) for “${q}”`;
  $("#queryResults").innerHTML = rows.map(frameHTML).join("") || `<div class="empty">No matches</div>`;
};

// ---------------------------------------------------------------- eval
async function renderEval() {
  const ev = await api("/api/eval");
  $("#evalBox").innerHTML = `
    <div class="eval-head">
      <div class="kpi"><div class="v">${ev.precision}</div><div class="l">alert precision</div></div>
      <div class="kpi"><div class="v">${ev.recall}</div><div class="l">alert recall</div></div>
      <div class="kpi"><div class="v">${ev.tp}/${ev.tp + ev.fn}</div><div class="l">expected alerts found</div></div>
      <div class="kpi"><div class="v">${ev.fp}</div><div class="l">false positives</div></div>
    </div>
    <p class="muted small">Ground truth = alerts a human analyst expects in each scripted scenario (±2 min). The look-alike scenario is
      a deliberate failure case: a third identical white sedan is merged with an earlier one, producing a false repeat-visit alert.</p>
    <table><tr><th>Scenario</th><th>Found</th><th>Missed</th><th>False positives</th></tr>
    ${ev.per_scenario.map((r) => `<tr><td>${r.scenario}</td><td class="ok">${r.tp.join("<br>") || "–"}</td>
      <td class="err">${r.fn.join("<br>") || "–"}</td><td class="err">${r.fp.join("<br>") || "–"}</td></tr>`).join("")}</table>`;
}

// ---------------------------------------------------------------- chat
function renderChat() {
  const log = state.chat[state.runId] || [];
  $("#chatLog").innerHTML = log.map(msgHTML).join("") || `<div class="empty">Ask about anything in this feed. The agent queries the index with tools.</div>`;
  $("#suggest").innerHTML = SUGGEST.default.map((s) => `<button type="button">${esc(s)}</button>`).join("");
  document.querySelectorAll("#suggest button").forEach((b) => (b.onclick = () => askAgent(b.textContent)));
  $("#chatLog").scrollTop = 1e9;
}
function msgHTML(m) {
  if (m.role === "user") return `<div class="msg-u">${esc(m.content)}</div>`;
  const tools = (m.tool_calls || []).map((t) => `<span>${esc(t.tool)}(${esc(Object.values(t.input || {}).filter(Boolean).join(", "))})</span>`).join("");
  const offline = m.mode === "fallback"
    ? `<div class="offline">Offline mode: answered by the keyword router (${esc(m.fallback_reason || "no LLM")}). Answers are simpler than the LLM agent's.</div>` : "";
  return `<div class="msg-a">${offline}${esc(m.content)}${tools ? `<div class="tools">${tools}</div>` : ""}</div>`;
}
async function askAgent(q) {
  const runId = state.runId;
  const log = (state.chat[runId] = state.chat[runId] || []);
  const history = log.map(({ role, content }) => ({ role, content }));
  log.push({ role: "user", content: q });
  log.push({ role: "assistant", content: "Thinking…" });
  renderChat();
  try {
    const r = await api(`/api/runs/${runId}/ask`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q, history }) });
    log[log.length - 1] = { role: "assistant", content: r.answer, tool_calls: r.tool_calls, mode: r.mode, fallback_reason: r.fallback_reason };
  } catch (err) {
    log[log.length - 1] = { role: "assistant", content: `Error: ${err.message}` };
  }
  if (state.runId === runId) renderChat();
}
$("#chatForm").onsubmit = (e) => { e.preventDefault(); const q = $("#chatInput").value.trim(); if (q) { $("#chatInput").value = ""; askAgent(q); } };

// ---------------------------------------------------------------- custom feed
$("#customBtn").onclick = () => { $("#customErr").textContent = ""; $("#customDlg").showModal(); };
$("#customRun").onclick = async (e) => {
  e.preventDefault();
  $("#customErr").textContent = "Running…";
  try {
    const r = await api("/api/custom", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ script: $("#customScript").value, name: "Custom feed" }) });
    $("#customDlg").close();
    await loadRuns();
    selectRun(r.run_id);
  } catch (err) { $("#customErr").textContent = err.message; }
};

init();
