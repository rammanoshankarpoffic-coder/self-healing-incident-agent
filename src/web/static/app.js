const state = {
  view: "overview",
  health: null,
  bundles: [],
  investigations: [],
  metrics: {},
  selectedId: null,
  detail: null,
  activeStream: null,
  liveEvents: [],
  liveRunId: null,
  reportMode: "html",
};

const STAGES = [
  { key: "incident_understanding", label: "1. Incident Understanding" },
  { key: "evidence_discovery", label: "2. Evidence Discovery" },
  { key: "hypothesis_generation", label: "3. Hypothesis Generation" },
  { key: "evidence_collection", label: "4. Evidence Collection" },
  { key: "root_cause_investigation", label: "5. Root-Cause Investigation" },
  { key: "independent_verification", label: "6. Independent Verification" },
  { key: "remediation_planning", label: "7. Remediation Planning" },
  { key: "report_generation", label: "8. Report Generation" },
];

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function sevPill(sev) {
  const s = String(sev || "unknown").toLowerCase();
  if (s === "critical" || s === "high") return `<span class="pill pill-bad">${esc(s.toUpperCase())}</span>`;
  if (s === "medium") return `<span class="pill pill-warn">${esc(s.toUpperCase())}</span>`;
  if (s === "low") return `<span class="pill pill-ok">${esc(s.toUpperCase())}</span>`;
  return `<span class="pill pill-neutral">${esc(s)}</span>`;
}

function statusPill(st) {
  const s = String(st || "unknown").toLowerCase();
  if (s === "completed" || s === "confirmed" || s === "verified") return `<span class="pill pill-ok">${esc(s)}</span>`;
  if (s === "failed" || s === "rejected") return `<span class="pill pill-bad">${esc(s)}</span>`;
  if (s === "running" || s === "investigating") return `<span class="pill pill-info">${esc(s)}</span>`;
  return `<span class="pill pill-warn">${esc(s)}</span>`;
}

async function api(url, opts) {
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

async function refreshAll() {
  const [health, invData, bundles] = await Promise.all([
    api("/api/health"),
    api("/api/investigations"),
    api("/api/bundles"),
  ]);
  state.health = health;
  state.investigations = invData.investigations || [];
  state.metrics = invData.metrics || {};
  state.bundles = bundles.bundles || [];

  const sysPill = document.getElementById("sys-status-pill");
  sysPill.className = `pill ${health.status === "healthy" ? "pill-ok" : "pill-bad"}`;
  sysPill.textContent = `System: ${health.status}`;

  const modPill = document.getElementById("model-status-pill");
  modPill.textContent = `${health.models.provider}: ${health.models.primary_model}`;

  const sel = document.getElementById("global-inv-select");
  const prev = state.selectedId;
  sel.innerHTML = state.investigations.length
    ? state.investigations.map((i) => `<option value="${esc(i.id)}">${esc(i.incident_id)} (${esc(i.id)})</option>`).join("")
    : `<option value="">No investigations yet</option>`;
  if (prev && state.investigations.some((i) => i.id === prev)) {
    sel.value = prev;
  } else if (state.investigations.length) {
    state.selectedId = state.investigations[0].id;
    sel.value = state.selectedId;
  }
  if (state.selectedId) {
    await loadDetail(state.selectedId);
  }
  renderView();
}

async function loadDetail(id) {
  if (!id) return;
  try {
    state.detail = await api(`/api/investigations/${encodeURIComponent(id)}`);
  } catch (e) {
    state.detail = null;
  }
}

function setView(view) {
  state.view = view;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.getElementById("sidebar").classList.remove("open");
  renderView();
}

function renderView() {
  const root = document.getElementById("view-root");
  const handlers = {
    overview: renderOverview,
    new: renderNewInvestigation,
    active: renderActiveInvestigation,
    history: renderHistory,
    reports: renderReports,
    evidence: renderEvidenceExplorer,
    hypotheses: renderHypotheses,
    graph: renderTimelineAndGraph,
    health: renderSystemHealth,
    models: renderModelConfig,
  };
  (handlers[state.view] || renderOverview)(root);
}

function renderOverview(root) {
  const m = state.metrics;
  const rows = state.investigations.slice(0, 8).map((i) => `
    <tr>
      <td><strong>${esc(i.incident_id)}</strong><br><span class="muted">${esc(i.id)}</span></td>
      <td>${esc(i.title)}</td>
      <td>${sevPill(i.severity)}</td>
      <td>${statusPill(i.status)}</td>
      <td>${i.confidence != null ? Math.round(i.confidence * 100) + "%" : "—"}</td>
      <td>${i.verified ? '<span class="pill pill-ok">Verified</span>' : '<span class="pill pill-neutral">Pending</span>'}</td>
      <td>${i.duration_s != null ? esc(i.duration_s) + "s" : "—"}</td>
      <td><button class="btn btn-sm btn-secondary" onclick="openReport('${esc(i.id)}')">Open Report</button></td>
    </tr>
  `).join("");

  root.innerHTML = `
    <div class="page-header">
      <div><h1 class="page-title">Incident Intelligence Overview</h1><p class="muted">Real-time operational summary from verified execution artifacts.</p></div>
      <button class="btn btn-primary" onclick="setView('new')">+ New Investigation</button>
    </div>
    <div class="grid grid-4">
      <div class="card"><h3>Total Investigations</h3><div class="kpi">${m.total ?? 0}</div><span class="muted">Stored &amp; active runs</span></div>
      <div class="card"><h3>Completed / Verified</h3><div class="kpi">${m.completed ?? 0} / ${m.verified ?? 0}</div><span class="muted">Active: ${m.active ?? 0} | Failed: ${m.failed ?? 0}</span></div>
      <div class="card"><h3>Avg Duration</h3><div class="kpi">${m.avg_duration_s != null ? m.avg_duration_s + "s" : "—"}</div><span class="muted">Measured wall-clock</span></div>
      <div class="card"><h3>Model Router</h3><div class="kpi" style="font-size:16px">${esc(state.health?.models?.primary_model || "—")}</div><span class="muted">Provider: ${esc(state.health?.models?.provider || "—")}</span></div>
    </div>
    <div class="card">
      <h3>Recent Investigations</h3>
      ${rows ? `<table><thead><tr><th>Incident</th><th>Summary</th><th>Severity</th><th>Status</th><th>Confidence</th><th>Verification</th><th>Duration</th><th>Action</th></tr></thead><tbody>${rows}</tbody></table>`
             : `<div class="empty-state">No investigations found yet. Start a new investigation to begin.</div>`}
    </div>
  `;
}

function renderNewInvestigation(root) {
  const opts = state.bundles.map((b) => `<option value="${esc(b.path)}">${esc(b.name)} (${b.files_count} files: ${esc(b.categories.join(", "))})</option>`).join("");
  root.innerHTML = `
    <div class="page-header"><h1 class="page-title">Start New Investigation</h1></div>
    <div class="card" style="max-width:720px">
      <h3>Incident Bundle &amp; Signal</h3>
      <div style="display:grid;gap:12px">
        <label>Select Incident Bundle<br>
          <select id="new-bundle" style="width:100%;margin-top:4px">${opts}</select>
        </label>
        <label>Custom Incident ID (optional)<br>
          <input id="new-inc-id" type="text" placeholder="e.g. INC-2026-001" style="width:100%;margin-top:4px">
        </label>
        <label>Observed Signal / Alert Description (optional)<br>
          <textarea id="new-signal" rows="3" placeholder="e.g. Revenue partition stale > 15m and HTTP 503 on /v2/invoices" style="width:100%;margin-top:4px"></textarea>
        </label>
        <div style="display:flex;gap:10px;align-items:center">
          <button class="btn btn-primary" id="start-inv-btn" type="button">Start Investigation</button>
          <span class="muted" id="start-inv-msg"></span>
        </div>
      </div>
    </div>
  `;
  document.getElementById("start-inv-btn").onclick = async () => {
    const bundle_path = document.getElementById("new-bundle").value;
    const incident_id = document.getElementById("new-inc-id").value.trim() || undefined;
    const signal = document.getElementById("new-signal").value.trim();
    const msg = document.getElementById("start-inv-msg");
    msg.textContent = "Launching investigation...";
    try {
      const res = await api("/api/investigations/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bundle_path, incident_id, signal }),
      });
      state.liveRunId = res.run_id;
      state.selectedId = res.run_id;
      state.liveEvents = [];
      connectStream(res.run_id);
      setView("active");
    } catch (e) {
      msg.textContent = "Error: " + e.message;
    }
  };
}

function connectStream(runId) {
  if (state.activeStream) state.activeStream.close();
  const es = new EventSource(`/api/investigations/${encodeURIComponent(runId)}/stream`);
  state.activeStream = es;
  es.onmessage = async (ev) => {
    const data = JSON.parse(ev.data);
    if (data.event === "stream_end") {
      es.close();
      await refreshAll();
      return;
    }
    state.liveEvents.push(data);
    if (state.view === "active") renderActiveInvestigation(document.getElementById("view-root"));
  };
}

function renderActiveInvestigation(root) {
  const events = state.liveEvents.length ? state.liveEvents : (state.detail?.events || []);
  const stageState = {};
  STAGES.forEach((s) => (stageState[s.key] = "pending"));
  events.forEach((e) => {
    if (e.event === "stage_start" && e.stage) stageState[e.stage] = "running";
    if (e.event === "stage_complete" && e.stage) stageState[e.stage] = "completed";
    if (e.event === "run_finished" && e.status === "failed") {
      Object.keys(stageState).forEach((k) => { if (stageState[k] === "running") stageState[k] = "failed"; });
    }
  });
  const stepperHtml = STAGES.map((s) => `
    <div class="step-box ${stageState[s.key]}">
      <strong>${s.label}</strong>
      <span class="muted" style="font-size:12px">${stageState[s.key].toUpperCase()}</span>
    </div>
  `).join("");
  const logLines = events.map((e) => `[${e.t ?? 0}s] ${e.event}${e.tool ? " (" + e.tool + ")" : ""}${e.stage ? " -> " + e.stage : ""}${e.error ? " ERROR: " + e.error : ""}`).join("\n");

  root.innerHTML = `
    <div class="page-header">
      <div><h1 class="page-title">Live Investigation Monitor</h1><p class="muted">Real-time backend execution trace &amp; stage progression.</p></div>
      <button class="btn btn-secondary" onclick="refreshAll()">Refresh</button>
    </div>
    <div class="card">
      <h3>Investigation Lifecycle Stepper</h3>
      <div class="stepper">${stepperHtml}</div>
    </div>
    <div class="card">
      <h3>Live Execution Events (${events.length})</h3>
      <pre style="max-height:360px">${esc(logLines || "No active stream. Start a new investigation or select a run.")}</pre>
    </div>
  `;
}

function renderHistory(root) {
  const rows = state.investigations.map((i) => `
    <tr>
      <td><strong>${esc(i.incident_id)}</strong><br><span class="muted">${esc(i.id)}</span></td>
      <td>${esc(i.title)}</td>
      <td>${sevPill(i.severity)}</td>
      <td>${statusPill(i.status)}</td>
      <td>${esc(i.first_affected_component)}</td>
      <td>${i.confidence != null ? Math.round(i.confidence * 100) + "%" : "—"}</td>
      <td><button class="btn btn-sm btn-primary" onclick="openReport('${esc(i.id)}')">View Report</button></td>
    </tr>
  `).join("");
  root.innerHTML = `
    <div class="page-header"><h1 class="page-title">Incident History</h1></div>
    <div class="card">
      ${rows ? `<table><thead><tr><th>Incident</th><th>Signal</th><th>Severity</th><th>Status</th><th>Component</th><th>Confidence</th><th>Actions</th></tr></thead><tbody>${rows}</tbody></table>`
             : `<div class="empty-state">No historical investigations found.</div>`}
    </div>
  `;
}

function renderReports(root) {
  const d = state.detail;
  if (!d) { root.innerHTML = `<div class="empty-state">Select an investigation to view its report.</div>`; return; }
  const id = encodeURIComponent(d.meta.id);
  const hd = d.human_decision || { package_status: "pending_human_decision", applied_status: "NOT APPLIED", latest_decision: null, audit_history: [] };
  const latest = hd.latest_decision;
  const histRows = (hd.audit_history || []).slice().reverse().map((h) => `
    <tr>
      <td>#${esc(h.seq)}</td>
      <td>${statusPill(h.decision)}</td>
      <td>${esc(h.reviewer)}</td>
      <td>${esc(h.reason)}${h.additional_investigation_details ? `<br><span class="muted">Details: ${esc(h.additional_investigation_details)}</span>` : ""}</td>
      <td>${esc(h.timestamp)}</td>
    </tr>
  `).join("");

  root.innerHTML = `
    <div class="page-header">
      <div><h1 class="page-title">Investigation Report: ${esc(d.meta.incident_id)}</h1></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn btn-sm ${state.reportMode === "html" ? "btn-primary" : "btn-secondary"}" onclick="state.reportMode='html';renderView()">HTML View</button>
        <button class="btn btn-sm ${state.reportMode === "md" ? "btn-primary" : "btn-secondary"}" onclick="state.reportMode='md';renderView()">Markdown View</button>
        <a class="btn btn-sm btn-secondary" href="/api/export/${id}/html">Download HTML</a>
        <a class="btn btn-sm btn-secondary" href="/api/export/${id}/md">Download MD</a>
        <a class="btn btn-sm btn-secondary" href="/api/export/${id}/json">Download JSON</a>
      </div>
    </div>
    <div class="card">
      <h3>Human Approval Gate &amp; Decision Audit Log</h3>
      <p>
        <span class="pill pill-warn">Package: ${esc(hd.package_status)}</span>
        <span class="pill pill-neutral">Remediation: ${esc(hd.applied_status)} (Never Auto-Applied)</span>
        ${latest ? `<span class="pill pill-info">Latest Decision: ${esc(latest.decision)}</span>` : `<span class="pill pill-neutral">No human decision recorded yet</span>`}
      </p>
      <div style="display:grid;gap:8px;max-width:760px;margin:10px 0">
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <input id="hd-reviewer" type="text" placeholder="Reviewer name / role (e.g. SRE Lead)" style="flex:1;min-width:200px">
          <input id="hd-reason" type="text" placeholder="Decision reason (required)" style="flex:2;min-width:260px">
        </div>
        <input id="hd-details" type="text" placeholder="Additional investigation details (required if Request More Investigation)">
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <button class="btn btn-sm btn-primary" onclick="submitHumanDecision('approve')">Approve (Record Only)</button>
          <button class="btn btn-sm btn-secondary" onclick="submitHumanDecision('reject')">Reject</button>
          <button class="btn btn-sm btn-secondary" onclick="submitHumanDecision('request_more_investigation')">Request More Investigation</button>
          <span id="hd-msg" class="muted"></span>
        </div>
      </div>
      ${histRows ? `<table><thead><tr><th>#</th><th>Decision</th><th>Reviewer</th><th>Reason &amp; Details</th><th>Timestamp (UTC)</th></tr></thead><tbody>${histRows}</tbody></table>` : ""}
    </div>
    ${state.reportMode === "html"
      ? `<iframe class="report-frame" srcdoc="${esc(d.report_html || '<p>No HTML report generated.</p>')}"></iframe>`
      : `<div class="card"><pre>${esc(d.report_md || "No Markdown report generated for this older run.")}</pre></div>`}
  `;
}

window.submitHumanDecision = async (decision) => {
  const d = state.detail;
  if (!d) return;
  const msg = document.getElementById("hd-msg");
  const reviewer = document.getElementById("hd-reviewer").value.trim() || "human_operator";
  const reason = document.getElementById("hd-reason").value.trim();
  const additional_investigation_details = document.getElementById("hd-details").value.trim();
  try {
    await api(`/api/investigations/${encodeURIComponent(d.meta.id)}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision, reviewer, reason, additional_investigation_details }),
    });
    await loadDetail(d.meta.id);
    renderView();
  } catch (e) {
    if (msg) msg.textContent = "Error: " + e.message;
  }
};

function renderEvidenceExplorer(root) {
  const evs = state.detail?.package?.evidence || [];
  const cov = state.detail?.level1_result?.evidence_coverage;
  const covHtml = cov && cov.discovered_files ? `
    <div class="card">
      <h3>Evidence Discovery &amp; Coverage (${Math.round((cov.coverage_ratio || 0) * 100)}%)</h3>
      <p><strong>Inspected (${(cov.inspected_files || []).length}):</strong> ${(cov.inspected_files || []).map((f) => `<code>${esc(f)}</code>`).join(" ") || '<span class="muted">none</span>'}</p>
      ${(cov.skipped_files || []).length ? `<p><strong>Skipped (${cov.skipped_files.length}):</strong></p><ul>${cov.skipped_files.map((s) => `<li><code>${esc(s.file)}</code> &mdash; ${esc(s.reason)}</li>`).join("")}</ul>` : ""}
    </div>
  ` : "";
  root.innerHTML = `
    <div class="page-header"><h1 class="page-title">Evidence Explorer (${evs.length})</h1></div>
    ${covHtml}
    <div class="card">
      <input id="ev-search" type="search" placeholder="Filter evidence by ID, tool, source, or text..." style="width:100%;margin-bottom:12px">
      <div id="ev-list"></div>
    </div>
  `;
  const draw = (q = "") => {
    const low = q.toLowerCase();
    const filtered = evs.filter((e) => !low || JSON.stringify(e).toLowerCase().includes(low));
    document.getElementById("ev-list").innerHTML = filtered.length ? filtered.map((e) => `
      <div class="card" style="margin-bottom:10px">
        <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px">
          <div><strong>${esc(e.evidence_id)}</strong> &middot; <span class="pill pill-info">${esc(e.tool)}</span> &middot; <code>${esc(e.source_ref)}</code></div>
          <div>${e.injection_flags?.length ? '<span class="pill pill-bad">Prompt Injection Detected</span>' : '<span class="pill pill-ok">Clean</span>'} <span class="muted">${esc(e.timestamp)}</span></div>
        </div>
        <pre>${esc(e.excerpt)}</pre>
      </div>
    `).join("") : `<div class="empty-state">No matching evidence items.</div>`;
  };
  draw();
  document.getElementById("ev-search").oninput = (ev) => draw(ev.target.value);
}

function renderHypotheses(root) {
  const hyps = state.detail?.package?.hypotheses || [];
  root.innerHTML = `
    <div class="page-header"><h1 class="page-title">Hypothesis Analysis (${hyps.length})</h1></div>
    <div class="grid grid-2">
      ${hyps.length ? hyps.map((h) => `
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
            <strong>${esc(h.hypothesis_id)}</strong> ${statusPill(h.status)}
          </div>
          <p>${esc(h.statement)}</p>
          <p><strong>Supporting:</strong> ${(h.supporting_evidence_ids || []).map((id) => `<span class="pill pill-ok">${esc(id)}</span>`).join(" ") || '<span class="muted">none</span>'}</p>
          <p><strong>Refuting:</strong> ${(h.refuting_evidence_ids || []).map((id) => `<span class="pill pill-bad">${esc(id)}</span>`).join(" ") || '<span class="muted">none</span>'}</p>
          <p class="muted"><strong>Rationale:</strong> ${esc(h.rationale || "—")}</p>
        </div>
      `).join("") : `<div class="empty-state">No hypotheses recorded.</div>`}
    </div>
  `;
}

function renderTimelineAndGraph(root) {
  const pkg = state.detail?.package;
  if (!pkg) { root.innerHTML = `<div class="empty-state">Select an investigation first.</div>`; return; }
  const tl = pkg.timeline || [];
  const claims = pkg.root_cause?.claims || [];
  const nodes = [];
  const seen = new Set();
  tl.forEach((t) => {
    if (!seen.has(t.component)) { seen.add(t.component); nodes.push({ id: t.component, ev: t.evidence_ids || [], desc: t.description }); }
  });
  (pkg.incident?.blast_radius || []).forEach((c) => {
    if (!seen.has(c)) { seen.add(c); nodes.push({ id: c, ev: [], desc: "Downstream impacted component" }); }
  });

  const w = Math.max(720, nodes.length * 190);
  const svgNodes = nodes.map((n, idx) => {
    const x = 30 + idx * 180, y = 70;
    const isRoot = n.id === pkg.root_cause?.where || n.id === pkg.incident?.first_affected_component;
    const stroke = isRoot ? "#b91c1c" : "#2563eb";
    const arrow = idx < nodes.length - 1 ? `<line x1="${x + 150}" y1="${y + 28}" x2="${x + 180}" y2="${y + 28}" stroke="#64748b" stroke-width="2" marker-end="url(#arr)"/>` : "";
    return `${arrow}<g class="graph-node" style="cursor:pointer" onclick="alert('${esc(n.id)}\\nEvidence: ${esc(n.ev.join(', ') || 'inferred')}\\n${esc(n.desc)}')">
      <rect x="${x}" y="${y}" width="150" height="56" rx="8" fill="var(--surface)" stroke="${stroke}" stroke-width="2"/>
      <text x="${x + 75}" y="${y + 25}" text-anchor="middle" fill="var(--ink)" font-size="12" font-weight="700">${esc(n.id.slice(0, 20))}</text>
      <text x="${x + 75}" y="${y + 42}" text-anchor="middle" fill="var(--muted)" font-size="10">${isRoot ? "Initiating / Root" : "Impacted / Signal"}</text>
    </g>`;
  }).join("");

  root.innerHTML = `
    <div class="page-header"><h1 class="page-title">Interactive Timeline &amp; Causal Graph</h1></div>
    <div class="card">
      <h3>Causal Propagation Graph (Click node for evidence)</h3>
      <div class="graph-wrap">
        <svg width="${w}" height="180" viewBox="0 0 ${w} 180">
          <defs><marker id="arr" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto"><path d="M0,0 L0,6 L6,3 z" fill="#64748b"/></marker></defs>
          ${svgNodes || '<text x="20" y="40" fill="var(--muted)">No causal nodes available.</text>'}
        </svg>
      </div>
    </div>
    <div class="card">
      <h3>Chronological Incident Timeline (${tl.length})</h3>
      ${tl.length ? `<table><thead><tr><th>Time</th><th>Component</th><th>Event</th><th>Evidence</th></tr></thead><tbody>
        ${tl.map((t) => `<tr><td>${esc(t.timestamp)}</td><td><code>${esc(t.component)}</code></td><td>${esc(t.description)}</td><td>${(t.evidence_ids || []).map((e) => `<span class="pill pill-info">${esc(e)}</span>`).join(" ")}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty-state">No timeline events.</div>`}
    </div>
  `;
}

function renderSystemHealth(root) {
  const val = state.detail?.validation;
  const ver = state.detail?.level1_result?.verification;
  root.innerHTML = `
    <div class="page-header"><h1 class="page-title">System Health &amp; Independent Validation</h1></div>
    <div class="grid grid-2">
      <div class="card">
        <h3>Read-Only Tool Registry (${state.health?.tools?.length || 0})</h3>
        <p>${(state.health?.tools || []).map((t) => `<span class="pill pill-neutral" style="margin:2px">${esc(t)}</span>`).join("")}</p>
      </div>
      <div class="card">
        <h3>Independent Output Validator</h3>
        ${val ? `<p>Status: ${val.passed ? '<span class="pill pill-ok">PASSED</span>' : '<span class="pill pill-bad">FAILED</span>'}</p>
          <ul>${(val.checks || []).map((c) => `<li>${c.passed ? "PASS" : "FAIL"} <strong>${esc(c.name)}</strong>: ${esc(c.detail)}</li>`).join("")}</ul>`
          : `<div class="empty-state">Select an investigation to inspect validation checks.</div>`}
      </div>
    </div>
    ${ver ? `<div class="card"><h3>Independent Root-Cause Verification</h3><p>${statusPill(ver.status)} ${esc(ver.final_justification)}</p>
      <ul>${(ver.checks || []).map((c) => `<li>${c.passed ? "PASS" : "FAIL"} <strong>${esc(c.name)}</strong>: ${esc(c.detail)}</li>`).join("")}</ul></div>` : ""}
  `;
}

function renderModelConfig(root) {
  const m = state.health?.models || {};
  root.innerHTML = `
    <div class="page-header"><h1 class="page-title">Model Routing &amp; Configuration</h1></div>
    <div class="card" style="max-width:720px">
      <h3>Active Routing Configuration</h3>
      <div style="display:grid;gap:10px">
        <label>Provider <input id="cfg-provider" value="${esc(m.provider || "gemini")}" style="width:100%"></label>
        <label>Primary Model <input id="cfg-primary" value="${esc(m.primary_model || "")}" style="width:100%"></label>
        <label>Reasoning Model (Diagnose/RCA) <input id="cfg-reasoning" value="${esc(m.reasoning_model || "")}" style="width:100%"></label>
        <label>Structured Model (Triage/Plan) <input id="cfg-structured" value="${esc(m.structured_model || "")}" style="width:100%"></label>
        <label>Fallback Models (comma-separated) <input id="cfg-fallbacks" value="${esc((m.fallback_models || []).join(","))}" style="width:100%"></label>
        <p class="muted">API Key Configured: <strong>${m.api_key_configured ? "Yes (hidden)" : "No"}</strong></p>
        <div><button class="btn btn-primary" id="save-cfg-btn" type="button">Apply Runtime Routing</button> <span id="cfg-msg" class="muted"></span></div>
      </div>
    </div>
  `;
  document.getElementById("save-cfg-btn").onclick = async () => {
    const msg = document.getElementById("cfg-msg");
    try {
      await api("/api/models/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          LLM_PROVIDER: document.getElementById("cfg-provider").value,
          LLM_MODEL: document.getElementById("cfg-primary").value,
          LLM_REASONING_MODEL: document.getElementById("cfg-reasoning").value,
          LLM_STRUCTURED_MODEL: document.getElementById("cfg-structured").value,
          LLM_FALLBACK_MODELS: document.getElementById("cfg-fallbacks").value,
        }),
      });
      msg.textContent = "Updated!";
      await refreshAll();
    } catch (e) {
      msg.textContent = "Error: " + e.message;
    }
  };
}

window.openReport = async (id) => {
  state.selectedId = id;
  document.getElementById("global-inv-select").value = id;
  await loadDetail(id);
  setView("reports");
};

document.querySelectorAll(".nav-item").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
document.getElementById("global-inv-select").addEventListener("change", async (e) => {
  state.selectedId = e.target.value;
  await loadDetail(state.selectedId);
  renderView();
});
document.getElementById("theme-toggle").addEventListener("click", () => {
  const html = document.documentElement;
  const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
  html.setAttribute("data-theme", next);
  document.getElementById("theme-toggle").textContent = next === "dark" ? "Light Mode" : "Dark Mode";
});
document.getElementById("menu-toggle").addEventListener("click", () => {
  document.getElementById("sidebar").classList.toggle("open");
});

refreshAll();
