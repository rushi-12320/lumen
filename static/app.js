/* Lumen console - plain JavaScript, no build step. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (v, d = 1) => v === null || v === undefined || Number.isNaN(v) ? "–" : Number(v).toFixed(d);
const pct = (v, d = 1) => v === null || v === undefined ? "–" : `${Number(v).toFixed(d)}%`;
const usd = v => v === null || v === undefined ? "–" : v < 0.01 ? `$${Number(v).toFixed(5)}` : `$${Number(v).toFixed(2)}`;
const ms = v => v === null || v === undefined ? "–" : v >= 1000 ? `${(v / 1000).toFixed(1).replace(/\.0$/, "")} s` : `${Math.round(v)} ms`;
const short = h => h ? `${h.slice(0, 10)}…${h.slice(-6)}` : "–";
/* times are stored in UTC and shown in the visitor's own time zone */
const toDate = ts => { if (!ts) return null; const d = new Date(/([zZ]|[+-]\d\d:?\d\d)$/.test(ts) ? ts : `${ts}Z`); return Number.isNaN(d.getTime()) ? null : d; };
const when = ts => { const d = toDate(ts); return d ? d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "–"; };
const clock = ts => { const d = toDate(ts); return d ? d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "–"; };
const TZ = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { return ""; } })();
const span = m => m >= 60 && m % 60 === 0 ? `${m / 60} h` : `${m} min`;
/* plain-language hints for terms a first-time visitor will not know */
const tip = (text, title) => `<span class="tip" tabindex="0" title="${esc(title)}">${text}</span>`;
const MODEL_TIPS = { "fast-model": "Sample name for a small, cheap, fast model (for example a 'mini' model).",
  "smart-model": "Sample name for a large, more capable and slower model." };
const mdl = m => MODEL_TIPS[m] ? tip(esc(m), MODEL_TIPS[m]) : esc(m);
const filt = f => { const k = Object.keys(f || {}); return !k.length ? "all routes" : k.length === 1 && f.name ? `route ${esc(f.name)}` : esc(JSON.stringify(f)); };
const sleep = t => new Promise(r => setTimeout(r, t));
const store = { get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* */ } } };

async function api(path, opts = {}) {
  const init = { method: opts.method || (opts.body ? "POST" : "GET"), headers: { "Content-Type": "application/json" } };
  if (opts.body) init.body = JSON.stringify(opts.body);
  const r = await fetch(path, init);
  if (!r.ok) {
    let m = r.statusText, j = null;
    try { j = await r.json(); m = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map(d => `${(d.loc || []).slice(-1)[0] || "request"}: ${d.msg}`).join("; ") : JSON.stringify(j.detail); } catch { /* */ }
    if (r.status === 409 && j && j.reload && demoReload()) location.href = j.reload;   // public demo: copy expired
    throw new Error(m);
  }
  return r.json();
}
function demoReload() {            // at most once a minute, so a browser that drops cookies cannot loop
  try {
    const t = Number(sessionStorage.getItem("lumenDemoReload") || 0);
    if (Date.now() - t < 60000) return false;
    sessionStorage.setItem("lumenDemoReload", String(Date.now()));
    return true;
  } catch { return false; }
}
function toast(msg, kind = "") { const t = $("#toast"); t.textContent = msg; t.className = `toast on ${kind}`; clearTimeout(toast._t); toast._t = setTimeout(() => t.className = "toast", 4500); }
const me = () => ($("#operator").value || "").trim();
function needName() { const n = me(); if (!n) { toast("Type your name in 'Signed in as' first - every decision is signed.", "bad"); $("#operator").focus(); } return n || null; }
const P = () => store.get("project", "PRJ-SUPPORT");

const badge = (t, c) => `<span class="badge ${c}">${esc(t)}</span>`;
const SC = { pending_approval: "b-warn", critic_blocked: "b-bad", applied: "b-ok", approved: "b-ok", rejected: "b-mute", critic_review: "b-info",
  open: "b-warn", acknowledged: "b-mute", completed: "b-ok", aborted: "b-bad", running: "b-info", match: "b-ok", diverged: "b-bad",
  allow: "b-ok", block: "b-bad", needs_approval: "b-warn", pending: "b-warn", executed: "b-ok", failed: "b-bad", ok: "b-ok", error: "b-bad",
  high: "b-bad", medium: "b-warn", low: "b-info", resolved: "b-ok" };
const st = s => badge(String(s ?? "").replace(/_/g, " "), SC[s] || "b-mute");
let META = null, OV = null, DEMO = null;

/* ------------------------------------------------------------------ nav + status */
const NAV = [
  ["Start", [["welcome", "Welcome & tour", "★", "", "demo"], ["connect", "Evaluate your model", "⇪"], ["playground", "Try it", "✦"]]],
  ["Observe", [["", "Home", "◎"], ["dashboards", "Dashboards", "▦"], ["traces", "Tracing", "≡"], ["observations", "Observations", "⋮"], ["sessions", "Sessions", "☰"], ["users", "Users", "☺"], ["topics", "Topics", "◇"],
    ["monitors", "Alerts & Incidents", "⚑", "inc"]]],
  ["Evaluate", [["review", "Annotation queues", "✎", "rev"], ["scores", "Scores", "◆"], ["evaluators", "Evaluators", "✓"], ["evals", "Datasets & Experiments", "⊿"]]],
  ["Prompts", [["prompts", "Prompt management", "❏"], ["lab", "Prompt playground", "▷"]]],
  ["Agents", [["agents", "Ops Agent", "⟳"], ["approvals", "Approvals", "✓", "appr"]]],
  ["Govern", [["guardrails", "Guardrails", "⛨"], ["ledger", "Audit Ledger", "⛓"], ["settings", "Settings & Keys", "⚙"]]],
];
function renderNav() {
  const route = location.hash.replace(/^#\/?/, "").split("?")[0];
  const cnt = OV ? { inc: OV.open_incidents, appr: OV.pending_proposals + OV.pending_llm, rev: OV.pending_reviews } : {};
  $("#nav").innerHTML = `<button type="button" class="goto" id="goto">⌕ Go to… <kbd>Ctrl K</kbd></button>` +
    NAV.map(([g, items]) => `<div class="grp">${g}</div>` + items.filter(x => x[4] !== "demo" || (DEMO && DEMO.demo)).map(([r, l, i, k]) =>
    `<a href="#/${r}" class="${route === r ? "on" : ""}"><span class="ico">${i}</span>${l}${k && cnt[k] ? `<span class="badge ${k === "inc" ? "b-bad" : k === "rev" ? "b-info" : "b-warn"}">${cnt[k]}</span>` : ""}</a>`).join("")).join("");
  $("#goto").onclick = openPalette;
}
/* Who made it, and what happens to what visitors type. Set LINKEDIN and EMAIL to show those links. */
const CREDIT = { name: "Rushi", github: "https://github.com/rushi-12320/lumen", linkedin: "", email: "" };
function renderFoot() {
  const links = [["GitHub", CREDIT.github], ["LinkedIn", CREDIT.linkedin], ["Email", CREDIT.email && `mailto:${CREDIT.email}`]].filter(x => x[1]);
  const ttl = DEMO && DEMO.demo ? ` Your demo copy is private to you and deleted after ${DEMO.ttl_minutes} min without use.` : "";
  $("#side-foot").innerHTML = `<div class="credit">Built by ${esc(CREDIT.name)}${links.map(([l, u]) => ` · <a href="${esc(u)}" target="_blank" rel="noopener">${l}</a>`).join("")}</div>
    <p class="small">Privacy: email addresses, phone numbers, card numbers, API keys and IP addresses you type are masked before anything is stored. Names are not.${ttl}</p>
    ${OV ? `<details class="small"><summary>Advanced</summary>${tip("Audit fingerprint", "The Merkle root: one hash that covers every entry in the audit log. If any past entry were edited, it would change.")}<br><code>${esc(short(OV.ledger.merkle_root))}</code></details>` : ""}`;
}
async function refreshStatus() {
  try { OV = await api(`/api/overview?project=${P()}&hours=24`); } catch (e) { $("#status-strip").innerHTML = `<span class="chip bad"><span class="dot"></span>${esc(e.message)}</span>`; return; }
  const chip = (c, t, why) => `<span class="chip ${c}" tabindex="0" title="${esc(why)}"><span class="dot"></span>${t}</span>`;
  $("#status-strip").innerHTML = [
    chip(OV.last_hour.error_rate > 5 ? "bad" : "ok", `errors ${pct(OV.last_hour.error_rate)} (1 h)`, "Share of requests that failed in the last hour."),
    chip(OV.last_hour.p95_latency_ms > 6000 ? "warn" : "ok", `slowest 5%: ${ms(OV.last_hour.p95_latency_ms)}`, "p95 latency: 95% of answers in the last hour were faster than this."),
    chip(OV.agents_paused ? "bad" : "ok", OV.agents_paused ? "agents PAUSED" : "agents active", "The ops agents that watch for problems and propose fixes. They never change anything without a person's approval."),
    chip(OV.ledger.ok ? "ok" : "bad", OV.ledger.ok ? "audit log intact" : "audit log BROKEN", `${OV.ledger.count} recorded actions. Each entry carries a fingerprint of the one before it, so any later edit is detected.`),
    chip(OV.llm.enabled ? "violet" : "", OV.llm.enabled ? `AI summaries: ${esc(OV.llm.model)}` : "AI summaries off",
      "Lumen can write summaries with a model on your own server (Ollama), only after approval. The checks themselves are rule-based and need no AI model."),
    OV.pending_llm ? chip("warn", `${OV.pending_llm} AI job(s) awaiting permission`, "Approve or reject them on the Approvals page.") : "",
  ].join("");
  renderFoot(); renderNav();
}
async function loadProjects() {
  const ps = await api("/api/projects");
  if (!ps.find(p => p.id === P())) store.set("project", ps[0] ? ps[0].id : "");
  $("#project").innerHTML = ps.map(p => `<option value="${esc(p.id)}" ${p.id === P() ? "selected" : ""}>${esc(p.name)} · ${Number(p.traces).toLocaleString()} traces</option>`).join("");
}
function startEvents() {
  const show = e => {
    const t = { agent_step: `<b>${esc(e.agent)}</b> ${esc(e.title)}`, run: `<b>orchestrator</b> ${esc(e.run_id)} ${esc(e.status)}`,
      incident: `<b>incident</b> [${esc(e.severity)}] ${esc(e.title)}`, proposal: `<b>proposal</b> ${esc(e.title)}`,
      decision: `<b>human</b> ${esc(e.by)} → ${esc(e.decision)} ${esc(e.id)}`, traces: `<b>ingest</b> ${esc(e.count)} traces`,
      llm_request: `<b>llm gate</b> ${esc(e.id)} ${esc(e.status || "awaiting permission")}`, prompt: `<b>prompt</b> ${esc(e.name)} v${esc(e.version)} ${esc(e.action)} by ${esc(e.by)}`,
      experiment: `<b>eval</b> ${esc(e.name)}`, killswitch: `<b>kill switch</b> ${e.paused ? "paused" : "resumed"} by ${esc(e.by)}` }[e.kind] || esc(e.kind);
    $("#ticker").innerHTML = `${esc(clock(e.ts))} · ${t}`;
  };
  try {
    const es = new EventSource("/api/events/stream");
    es.onmessage = m => { const e = JSON.parse(m.data); show(e); if (["run", "decision", "llm_request", "prompt", "killswitch"].includes(e.kind)) refreshStatus(); };
  } catch { /* */ }
}

/* ------------------------------------------------------------------ drawer & charts */
function openDrawer(html, wide = false) {
  $("#drawer").innerHTML = `<div class="row" style="justify-content:flex-end"><button class="icon-btn" id="dclose" aria-label="Close">✕</button></div>${html}`;
  $("#drawer").classList.toggle("wide", wide);
  $("#drawer").classList.add("on"); $("#drawer-bg").classList.add("on"); $("#dclose").onclick = closeDrawer;
}
function closeDrawer() { $("#drawer").classList.remove("on"); $("#drawer-bg").classList.remove("on"); }

function lineChart(points, series, { h = 200, fmtY = v => fmt(v, 0) } = {}) {
  const W = 760, H = h, L = 52, R = 12, T = 10, B = 24;
  const ys = series.flatMap(s => points.map(p => p[s.key])).filter(v => v !== null && v !== undefined);
  if (!points.length || !ys.length) return `<div class="empty">No data</div>`;
  const ymax = Math.max(...ys, ...series.filter(s => s.ref !== undefined).map(s => s.ref)) * 1.1 || 1;
  const x = i => L + (i * (W - L - R)) / Math.max(1, points.length - 1), y = v => T + (H - T - B) * (1 - v / ymax);
  let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img">`;
  for (let k = 0; k <= 4; k++) { const v = (k * ymax) / 4; s += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" style="stroke:var(--line)"/><text x="${L - 6}" y="${y(v) + 3}" text-anchor="end">${esc(fmtY(v))}</text>`; }
  for (const se of series) {
    if (se.ref !== undefined) { s += `<line x1="${L}" x2="${W - R}" y1="${y(se.ref)}" y2="${y(se.ref)}" stroke="${se.color}" stroke-dasharray="5 4"/>`; continue; }
    if (se.bars) {
      const bw = Math.max(2, (W - L - R) / points.length - 3);
      points.forEach((p, i) => { const v = p[se.key]; if (v) s += `<rect x="${x(i) - bw / 2}" y="${y(v)}" width="${bw}" height="${H - B - y(v)}" fill="${se.color}" opacity=".7"><title>${se.name}: ${v}</title></rect>`; });
      continue;
    }
    const pts = points.map((p, i) => p[se.key] === null || p[se.key] === undefined ? null : `${x(i)},${y(p[se.key])}`).filter(Boolean);
    s += `<polyline fill="none" stroke="${se.color}" stroke-width="2" points="${pts.join(" ")}"/>`;
  }
  [0, Math.floor(points.length / 2), points.length - 1].forEach(i => s += `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${esc(clock(points[i].ts))}</text>`);
  return s + `</svg><div class="legend">${series.map(se => `<span><i style="background:${se.color}"></i>${esc(se.name)}</span>`).join("")}</div>`;
}

function md(text) {
  const lines = esc(text).split("\n"); let html = "", list = false;
  for (const ln of lines) {
    if (ln.startsWith("- ")) { if (!list) { html += "<ul>"; list = true; } html += `<li>${ln.slice(2)}</li>`; continue; }
    if (list) { html += "</ul>"; list = false; }
    if (ln.startsWith("## ")) html += `<h2>${ln.slice(3)}</h2>`; else if (ln.startsWith("# ")) html += `<h1>${ln.slice(2)}</h1>`; else if (ln.trim()) html += `<p>${ln}</p>`;
  }
  return `<div class="md">${html}${list ? "</ul>" : ""}</div>`;
}

const V = {};
const view = () => $("#view");
const errCard = e => `<div class="card"><h2 class="bad-t">Could not load</h2><p class="muted">${esc(e.message || e)}</p></div>`;
const kpi = (l, v, n, cls = "") => `<div class="card kpi"><div class="lbl">${l}</div><div class="val ${cls}">${v}</div><div class="note">${n}</div></div>`;
const tl = id => `<a href="#" data-trace="${esc(id)}" class="mono">${esc(id.slice(0, 10))}</a>`;

/* ------------------------------------------------------------------ Try it (playground) */
const PLAY = { turns: [], sel: -1, variant: store.get("playVariant", "grounded"), session: null, info: null, busy: false };
const piiMark = t => esc(t).replace(/\[(EMAIL|PHONE|CARD|API_KEY|AWS_KEY|IP)\]/g, '<mark class="pii">[$1]</mark>');
const twoLines = () => `pip install ${location.origin}${META && META.sdk ? META.sdk.wheel : "/sdk/"}\n\nimport lumen_sdk\nlumen_sdk.init(api_key="lmn_…", host="${location.origin}")`;
function copyText(text) {
  try { navigator.clipboard.writeText(text).then(() => toast("Copied", "ok"), () => toast("Select the text and copy it", "bad")); } catch { toast("Select the text and copy it", "bad"); }
}
function nextStep() {
  if (window.LUMEN_CLOUD) return { href: "/app/onboarding", label: "Get your key", note: "Create a key on the Get started page, then add these two lines to your app." };
  if (window.LUMEN_DEMO) return { href: window.LUMEN_DEMO.signup || "/signup", label: "Start free", note: "Sign up free for your own key, then add these two lines to your app." };
  return { href: "#/settings", label: "Create a key", note: "Create a key under Settings & Keys, then add these two lines to your app." };
}
V.playground = async () => {
  PLAY.info = PLAY.info || await api("/api/playground");
  PLAY.session = PLAY.session || `play-${Math.random().toString(36).slice(2, 10)}`;
  const I = PLAY.info, nx = nextStep();
  const intro = I.live_model ? `Chat with a live Ollama model grounded in help-center articles. Lumen checks each answer and flags prompt injection.`
    : `Chat with a sample support bot. Each answer becomes a real trace: Lumen masks personal data before storing it, checks the answer against the help-center articles the bot used, and flags prompt injection. No code and no API key needed.`;
  view().innerHTML = `<h1>Try it</h1><p class="sub">${esc(intro)}</p>
  <div class="play"><div class="card play-chat">
      <div class="seg" role="radiogroup" aria-label="Bot version">${I.variants.map(v => `<button type="button" role="radio" data-var="${esc(v.id)}">${esc(v.label)}</button>`).join("")}</div>
      <p class="small muted" id="pnote"></p>
      <div class="msgs" id="pmsgs" aria-live="polite"></div>
      <div class="chips">${I.samples.map(x => `<button type="button" class="chipq" data-q="${esc(x.text)}" title="${esc(x.why)}">${esc(x.text)}</button>`).join("")}</div>
      <form class="pform" id="pform"><input id="pin" maxlength="2000" placeholder="Ask about passwords, invoices, the API…" autocomplete="off" aria-label="Your question"><button class="btn primary" id="psend">Send</button></form>
      <p class="small muted">${esc(I.note)}${window.LUMEN_CLOUD ? " These traces are tagged playground and count toward your monthly traces." : ""}</p></div>
    <div class="card" id="pside"></div></div>
  <div class="card mt"><h2>Your own app, in two lines</h2><p class="small muted">${esc(nx.note)} Every OpenAI, Anthropic and Gemini call is then traced and checked like the answers above, including async and streaming calls.</p>
    <code class="blk">${esc(twoLines())}</code>
    <div class="row mt"><a class="btn primary" href="${esc(nx.href)}">${esc(nx.label)}</a><button class="btn" id="p2copy" type="button">Copy</button><span class="small muted">Other languages and frameworks: OpenTelemetry, see <a href="#/settings">Settings &amp; Keys</a>.</span></div></div>`;
  const seg = () => {
    $$("[data-var]").forEach(b => { const on = b.dataset.var === PLAY.variant; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); });
    $("#pnote").textContent = (I.variants.find(v => v.id === PLAY.variant) || {}).note || "";
  };
  $$("[data-var]").forEach(b => b.onclick = () => { PLAY.variant = b.dataset.var; store.set("playVariant", PLAY.variant); seg(); });
  $$("[data-q]").forEach(b => b.onclick = () => playSend(b.dataset.q));
  $("#pform").onsubmit = e => { e.preventDefault(); const q = $("#pin").value; $("#pin").value = ""; playSend(q); };
  $("#p2copy").onclick = () => copyText(twoLines());
  seg(); playMsgs(); playSide();
};
function playMsgs() {
  const box = $("#pmsgs");
  if (!box) return;
  box.innerHTML = PLAY.turns.length ? PLAY.turns.map((t, i) => `<div class="msg me">${esc(t.q)}</div>` + (t.res
    ? `<button type="button" class="msg bot ${i === PLAY.sel ? "on" : ""}" data-turn="${i}" aria-pressed="${i === PLAY.sel}"><span>${esc(t.res.answer)}</span><span class="msg-meta">${t.res.checks.map(c => `<i class="ck ${c.passed ? "ok" : c.security ? "vio" : "bad"}" title="${esc(c.label)}: ${c.passed ? "pass" : "flagged"}"></i>`).join("")}<span>${esc(t.res.variant_label)} · ${t.res.checks.some(c => !c.passed) ? `${t.res.checks.filter(c => !c.passed).length} flagged` : "all checks passed"}</span></span></button>`
    : t.err ? `<div class="msg bot err">${esc(t.err)}</div>` : `<div class="msg bot typing" role="status" aria-label="The bot is answering"><span></span><span></span><span></span></div>`)).join("")
    : `<div class="empty small">Pick an example below, or type your own question.</div>`;
  box.scrollTop = box.scrollHeight;
  $$("[data-turn]", box).forEach(b => b.onclick = () => { PLAY.sel = Number(b.dataset.turn); playMsgs(); playSide(); });
}
function playSide() {
  const el = $("#pside");
  if (!el) return;
  const t = PLAY.turns[PLAY.sel], r = t && t.res;
  if (!r) { el.innerHTML = `<h2>What Lumen saw</h2><div class="empty">Send a message. The checks for each answer appear here, with a link to the full trace.</div>`; return; }
  const bad = r.checks.filter(c => !c.passed && !c.security);
  const [cls, text] = bad.length ? ["bad", `Lumen caught ${bad.length} problem${bad.length > 1 ? "s" : ""} in this answer`] : r.flagged ? ["vio", "Answer OK, but the question was flagged"] : ["ok", "All checks passed"];
  el.innerHTML = `<h2>What Lumen saw</h2><div class="verdict ${cls}">${esc(text)}</div>${r.tips.map(x => `<p class="small">${esc(x)}</p>`).join("")}
    <h3 class="mt">Checks</h3>${r.checks.map(c => `<div class="find ${c.passed ? "pass" : c.security ? "warn" : "fail"}">${badge(c.passed ? "pass" : c.security ? "flag" : "fail", c.passed ? "b-ok" : c.security ? "b-vio" : "b-bad")} <b>${esc(c.label)}</b> <span class="small muted">${esc(c.detail)}</span></div>`).join("")}
    <div class="pstats"><div><b>${ms(r.latency_ms)}</b><span>latency${r.live_model ? "" : " (simulated)"}</span></div><div><b>${r.tokens_in}/${r.tokens_out}</b><span>tokens in / out</span></div><div><b>${usd(r.cost)}</b><span>${mdl(r.model)}</span></div><div><b>${r.stored.redactions}</b><span>personal data masked</span></div></div>
    <h3 class="mt">Stored in Lumen</h3><div class="small muted">Question</div><div class="txt">${piiMark(r.stored.input)}</div><div class="small muted">Answer</div><div class="txt">${piiMark(r.stored.output)}</div>
    <h3>Articles the bot used</h3>${r.retrieved.length ? r.retrieved.map(d => `<div class="find"><b>${esc(d.title)}</b> <span class="small muted">match ${fmt(d.score, 1)}</span><div class="small">${piiMark(d.text)}</div></div>`).join("") : '<p class="small muted">None matched, so there is nothing to check the answer against.</p>'}
    <div class="row mt"><a href="#" class="btn" data-trace="${esc(r.trace_id)}">Open the full trace</a><a class="btn" href="#/traces">All traces</a></div>`;
}
async function playSend(q) {
  q = (q || "").trim();
  if (!q || PLAY.busy) return;
  PLAY.busy = true;
  const b = $("#psend"); if (b) b.disabled = true;
  const turn = { q };
  PLAY.turns.push(turn);
  if (PLAY.turns.length > 40) PLAY.turns.shift();
  playMsgs();
  try {
    const [res] = await Promise.all([api("/api/playground/chat", { body: { project: P(), message: q, variant: PLAY.variant, session: PLAY.session } }), sleep(400)]);
    turn.res = res; PLAY.sel = PLAY.turns.indexOf(turn);
  } catch (e) { turn.err = e.message; }
  PLAY.busy = false;
  const b2 = $("#psend"); if (b2) b2.disabled = false;
  playMsgs(); playSide(); refreshStatus();
}

/* ------------------------------------------------------------------ Overview */
V[""] = async () => {
  const o = OV || await api(`/api/overview?project=${P()}&hours=24`);
  const s = o.summary;
  const brk = (rows, label) => `<div class="tbl-wrap"><table><thead><tr><th>${label}</th><th class="num">Requests</th><th class="num">Errors</th><th class="num">${tip("p95", "95% of requests were faster than this.")}</th><th class="num">Cost</th><th class="num">${tip("Eval pass", "Share of answers that passed every automatic check.")}</th><th class="num">${tip("Grounded", "How much of each answer is backed by the documents the bot retrieved (0 to 1).")}</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td class="mono">${label === "Model" ? mdl(r.value) : esc(r.value)}</td><td class="num">${r.requests}</td><td class="num">${pct(r.error_rate)}</td><td class="num">${ms(r.p95_latency_ms)}</td><td class="num">${usd(r.cost_total)}</td><td class="num">${pct(r.eval_pass_rate)}</td><td class="num">${fmt(r.groundedness_avg, 2)}</td></tr>`).join("")}</tbody></table></div>`;
  view().innerHTML = `<h1>Overview</h1><p class="sub">Last 24 h up to ${esc(when(o.window.until))}${TZ ? ` (your time zone, ${esc(TZ)})` : ""} · production prompts ${Object.entries(o.production_prompts).map(([n, v]) => `<span class="mono">${esc(n)} v${v}</span>`).join(", ") || "none"}</p>
  <div class="grid g6">${kpi("Requests", s.requests, `${o.last_hour.requests} in the last hour`)}${kpi("Error rate", pct(s.error_rate, 2), `last hour ${pct(o.last_hour.error_rate, 2)}`, s.error_rate > 5 ? "bad-t" : "ok-t")}
    ${kpi("p95 latency", ms(s.p95_latency_ms), `last hour ${ms(o.last_hour.p95_latency_ms)}`, o.last_hour.p95_latency_ms > 6000 ? "warn-t" : "")}
    ${kpi("Cost", usd(s.cost_total), `${usd(s.cost_per_request)} / request`)}${kpi("Eval pass rate", pct(s.eval_pass_rate), `groundedness ${fmt(s.groundedness_avg, 2)}`, s.eval_pass_rate < 90 ? "warn-t" : "ok-t")}
    ${kpi("Security", `${s.pii_leaks} / ${s.injection_attempts}`, "PII leaks / injection attempts", s.pii_leaks ? "bad-t" : "")}</div>
  <div class="grid g2 mt"><div class="card"><h2>Latency p95</h2>${lineChart(o.series, [{ key: "p95_latency_ms", name: "p95 latency (ms)", color: "#8b9dff" }, { ref: 6000, name: "alert 6000 ms", color: "#ef5b5b" }])}</div>
    <div class="card"><h2>Quality</h2>${lineChart(o.series.map(p => ({ ...p, g: p.groundedness_avg === null ? null : p.groundedness_avg * 100 })), [{ key: "eval_pass_rate", name: "eval pass rate %", color: "#2fbf9b" }, { key: "g", name: "groundedness × 100", color: "#e8b339" }, { ref: 75, name: "groundedness alert", color: "#ef5b5b" }])}</div>
    <div class="card"><h2>Traffic & errors</h2>${lineChart(o.series.map(p => ({ ...p, err: p.requests ? Math.round(p.requests * (p.error_rate || 0) / 100) : 0 })), [{ key: "requests", name: "requests / hour", color: "#5aa9e6", bars: true }, { key: "err", name: "errors", color: "#ef5b5b" }])}</div>
    <div class="card"><h2>Cost</h2>${lineChart(o.series, [{ key: "cost_total", name: "USD / hour", color: "#a78bfa" }], { fmtY: v => `$${v.toFixed(3)}` })}</div></div>
  <div class="grid g2 mt"><div class="card"><h2>By route</h2>${brk(o.by_route, "Route")}</div><div class="card"><h2>By model</h2>${brk(o.by_model, "Model")}</div>
    <div class="card"><h2>By prompt version</h2>${brk(o.by_prompt, "Version")}</div>
    <div class="card"><h2>Online evaluators</h2><table><tbody>${Object.entries(o.evals).map(([k, v]) => `<tr><td>${esc(k)}<div class="small muted">${esc(META.evaluators[k] || "")}</div></td><td class="num">${v.n}</td><td class="num ${v.pass_rate < 90 ? "warn-t" : "ok-t"}">${pct(v.pass_rate)}</td></tr>`).join("")}</tbody></table></div></div>`;
};

/* ------------------------------------------------------------------ Tracing explorer */
const XS = { query: "", hours: 24, sel: {}, sort: "time", list: [], picked: new Set() };
const FACET_LABEL = { environment: "Environment", name: "Name", tag: "Tags", model: "Model", status: "Status", version: "Prompt version", release: "Release" };
const FACET_PARAM = { environment: "environments", name: "names", tag: "tags", model: "models", status: "statuses", version: "versions", release: "releases" };
const QUERY_HELP = "Filters: env:production · release:1.3.0 · tag:enterprise · latency:>2 (seconds) · model:smart-model · name:rag_answer · status:error · version:3 · user:… · session:… · " +
  "failed:groundedness (or failed:any) · feedback:down · scores.user_feedback:<0.5 · cost:>0.01 · tokens:>2000 · pii:true · injection:true · " +
  "reviewed:false · \"words in the question or answer\". Put - in front to exclude, e.g. -name:chat.";
const PRESETS = [["Quality", "failed:any", "Answers that failed an automatic check"], ["Slow", "latency:>6", "Slower than 6 seconds"],
  ["Cost", "cost:>0.004", "The most expensive requests", "cost"], ["Bad feedback", "feedback:down", "Users gave a thumbs down"]];
const myViews = () => { try { return JSON.parse(store.get("lumenViews", "[]")); } catch { return []; } };
function xParams(extra = {}) {
  const p = new URLSearchParams({ project: P(), ...extra });
  if (XS.query.trim()) p.set("query", XS.query.trim());
  if (XS.hours) p.set("hours", XS.hours);
  Object.entries(XS.sel).forEach(([k, v]) => v.length && p.set(FACET_PARAM[k], v.join(",")));
  return p;
}
function histogramSvg(h) {
  const b = h.buckets; if (!b.length) return `<div class="empty small">No traces in this range</div>`;
  const W = 900, H = 110, L = 34, B = 18, max = Math.max(1, ...b.map(x => x.n)), bw = (W - L) / b.length;
  let s = `<svg class="chart hist" viewBox="0 0 ${W} ${H}" role="img" aria-label="Traces over time">`;
  [0, max].forEach(v => { const y = 6 + (H - B - 6) * (1 - v / max); s += `<text x="${L - 6}" y="${y + 3}" text-anchor="end">${v}</text>`; });
  b.forEach((x, i) => {
    const hN = (H - B - 6) * x.n / max, hF = (H - B - 6) * (x.failed + x.errors) / max, X = L + i * bw;
    s += `<rect x="${X + 1}" y="${H - B - hN}" width="${Math.max(1, bw - 2)}" height="${hN}" fill="#8b9dff" opacity=".75"><title>${when(x.ts)}: ${x.n} traces, ${x.failed + x.errors} with problems</title></rect>`;
    if (hF) s += `<rect x="${X + 1}" y="${H - B - hF}" width="${Math.max(1, bw - 2)}" height="${hF}" fill="#ef5b5b" opacity=".85" pointer-events="none"/>`;
  });
  [[0, "start"], [Math.floor(b.length / 2), "middle"], [b.length - 1, "end"]].forEach(([i, a]) => s += `<text x="${a === "start" ? L : a === "end" ? W - 2 : L + i * bw + bw / 2}" y="${H - 4}" text-anchor="${a}">${esc(clock(b[i].ts))}</text>`);
  return s + `</svg><div class="legend"><span><i style="background:#8b9dff"></i>traces</span><span><i style="background:#ef5b5b"></i>with problems</span><span>${h.bucket_min >= 60 ? span(h.bucket_min) : `${h.bucket_min} min`} per bar</span></div>`;
}
const scoreChips = ss => (ss || []).map(s => s.string_value && s.data_type === "CATEGORICAL" ? badge(`${s.name}: ${s.string_value}`, "b-info")
  : badge(`${s.name === "user_feedback" ? (s.value >= 0.5 ? "👍" : "👎") : s.name} ${s.name === "user_feedback" ? "" : s.string_value || fmt(s.value, 2)}`.trim(), s.value >= 0.5 ? "b-ok" : "b-bad")).join(" ");

V.traces = async (q) => {
  if (q.get("query") !== null) { XS.query = q.get("query"); XS.sel = {}; }
  if (q.get("failed")) XS.query = "failed:any";
  if (q.get("hours")) XS.hours = Number(q.get("hours")) || 0;
  let offset = 0;
  view().innerHTML = `<h1>Tracing</h1><p class="sub">Every request your app made, with its steps, timing, cost, checks and scores. Personal data is masked before storage.</p>
  <div class="xq"><input id="xq" value="${esc(XS.query)}" placeholder="Search, e.g. latency:>2  model:smart-model  failed:groundedness  -name:chat  feedback:down" aria-label="Search traces">
    ${tip("?", QUERY_HELP)}
    <select id="xh" aria-label="Time range">${[[1, "Last hour"], [6, "Last 6 h"], [24, "Last 24 h"], [168, "Last 7 days"], [0, "All time"]].map(([v, l]) => `<option value="${v}" ${Number(XS.hours) === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
  <div class="row xviews">${PRESETS.map(([l, qq, why, sort], i) => `<button type="button" class="btn sm ${XS.query === qq ? "on" : ""}" data-preset="${i}" title="${esc(why)}">${l}</button>`).join("")}
    <select id="xmine" aria-label="My views"><option value="">My views (${myViews().length})</option>${myViews().map((v, i) => `<option value="${i}">${esc(v.name)}</option>`).join("")}</select>
    <button type="button" class="btn sm" id="xsave">Save view</button><button type="button" class="linkbtn" id="xclear">Clear filters</button>
    <span class="flex1"></span><label class="small muted">Sort <select id="xsort"><option value="time">newest</option><option value="latency">slowest</option><option value="cost">most expensive</option><option value="tokens">most tokens</option></select></label></div>
  <div class="xlay"><aside class="card facets" id="facets" aria-label="Filters"><div class="muted small">Loading filters…</div></aside>
    <div class="xmain"><div class="card" id="hist"></div>
      <div class="card mt"><div class="row xbulk"><span class="small muted" id="cnt"></span><span class="flex1"></span><span class="small muted" id="npick"></span>
        ${queueMenu("xq-menu")}${exportMenu("x-export")}<button type="button" class="btn sm" id="tick">+20 live traces</button></div>
      <div class="tbl-wrap"><table class="xt"><thead><tr><th><input type="checkbox" id="xall" aria-label="Select all"></th><th>Time</th><th>Name</th><th>Model</th><th class="num">Latency</th><th class="num">Tokens</th><th class="num">Cost</th><th>Checks</th><th>Scores</th><th>Input</th></tr></thead><tbody id="rows"></tbody></table></div>
      <div class="row mt"><span class="flex1"></span><button class="btn sm" id="more">Load more</button></div></div></div></div>`;
  $("#xsort").value = XS.sort;
  const facetsLoad = async () => {
    const f = await api(`/api/traces/facets?${xParams()}`);
    $("#facets").innerHTML = `<div class="row" style="justify-content:space-between"><b>Filters</b><span class="small muted">none ticked = all</span></div>` +
      Object.keys(FACET_LABEL).map(k => `<details class="fg" open><summary>${FACET_LABEL[k]}</summary>${(f[k] || []).map(x => `<label class="fv"><input type="checkbox" data-fk="${k}" value="${esc(x.value)}" ${(XS.sel[k] || []).includes(String(x.value)) ? "checked" : ""}><span>${k === "model" ? mdl(x.value) : k === "version" ? `v${esc(x.value)}` : esc(x.value)}</span><span class="fn">${Number(x.n).toLocaleString()}</span></label>`).join("") || '<div class="small muted">–</div>'}</details>`).join("") +
      `<details class="fg" open><summary>${tip("Failing check", "Click one to show only traces that failed it.")}</summary>${(f.failed || []).map(x => `<button type="button" class="fv fbtn" data-fail="${esc(x.value)}"><span>${esc(x.value)}</span><span class="fn">${x.n}</span></button>`).join("") || '<div class="small muted">none</div>'}</details>`;
    $$("[data-fk]").forEach(c => c.onchange = () => { XS.sel[c.dataset.fk] = $$(`[data-fk="${c.dataset.fk}"]`).filter(x => x.checked).map(x => x.value); reload(); });
    $$("[data-fail]").forEach(b => b.onclick = () => { XS.query = `${XS.query.replace(/(^|\s)failed:\S+/g, "").trim()} failed:${b.dataset.fail}`.trim(); $("#xq").value = XS.query; reload(); });
  };
  const load = async (append) => {
    const d = await api(`/api/traces?${xParams({ limit: 50, offset, sort: XS.sort })}`);
    XS.list = append ? XS.list.concat(d.items.map(t => t.id)) : d.items.map(t => t.id);
    const h = d.items.map(t => `<tr class="click" data-trace="${esc(t.id)}"><td data-nostop><input type="checkbox" data-pick="${esc(t.id)}" ${XS.picked.has(t.id) ? "checked" : ""} aria-label="Select trace"></td><td class="small nowrap">${esc(when(t.ts))}</td><td>${esc(t.name)}</td><td class="small nowrap">${mdl(t.model)}</td>
      <td class="num ${t.latency_ms > 6000 ? "bad-t" : t.latency_ms > 2000 ? "warn-t" : ""}">${ms(t.latency_ms)}</td><td class="num">${(t.tokens_in || 0) + (t.tokens_out || 0)}</td><td class="num">${usd(t.cost)}</td>
      <td class="small">${t.status === "error" ? badge("error", "b-bad") : ""}${t.eval_failed.map(e => badge(e, "b-bad")).join(" ")}${t.injection ? badge("injection", "b-vio") : ""}${t.redactions ? badge(`${t.redactions} masked`, "b-info") : ""}</td>
      <td class="small">${scoreChips(t.scores)}</td><td class="small muted clip">${esc(t.input)}</td></tr>`).join("");
    $("#rows").innerHTML = append ? $("#rows").innerHTML + h : (h || `<tr><td colspan="10" class="empty">No traces match. Try a wider time range or clear the filters.</td></tr>`);
    $("#cnt").textContent = `${Math.min(offset + d.items.length, d.total).toLocaleString()} of ${d.total.toLocaleString()} traces`; $("#more").disabled = offset + d.items.length >= d.total;
    $$("[data-pick]").forEach(c => { c.onclick = e => e.stopPropagation(); c.onchange = () => { c.checked ? XS.picked.add(c.dataset.pick) : XS.picked.delete(c.dataset.pick); picked(); }; });
  };
  const picked = () => { $("#npick").textContent = XS.picked.size ? `${XS.picked.size} selected` : ""; };
  const reload = async () => {
    offset = 0; XS.picked.clear(); picked(); $("#xall").checked = false;
    $$("[data-preset]").forEach(b => b.classList.toggle("on", PRESETS[b.dataset.preset][1] === XS.query.trim()));
    try { await Promise.all([load(), facetsLoad(), api(`/api/traces/histogram?${xParams()}`).then(h => $("#hist").innerHTML = histogramSvg(h))]); }
    catch (e) { $("#rows").innerHTML = `<tr><td colspan="10" class="bad-t">${esc(e.message)}</td></tr>`; }
  };
  $("#xq").onkeydown = e => { if (e.key === "Enter") { XS.query = $("#xq").value; reload(); } };
  $("#xq").oninput = () => { clearTimeout(V._q); V._q = setTimeout(() => { XS.query = $("#xq").value; reload(); }, 600); };
  $("#xh").onchange = () => { XS.hours = Number($("#xh").value); reload(); };
  $("#xsort").onchange = () => { XS.sort = $("#xsort").value; reload(); };
  $$("[data-preset]").forEach(b => b.onclick = () => { const p = PRESETS[b.dataset.preset]; XS.query = XS.query.trim() === p[1] ? "" : p[1]; XS.sort = XS.query && p[3] ? p[3] : "time"; $("#xq").value = XS.query; $("#xsort").value = XS.sort; reload(); });
  $("#xclear").onclick = () => { XS.query = ""; XS.sel = {}; XS.sort = "time"; $("#xq").value = ""; $("#xsort").value = "time"; reload(); };
  $("#xsave").onclick = () => { const name = prompt("Name this view", XS.query || "My view"); if (!name) return; const v = myViews(); v.push({ name, query: XS.query, sel: XS.sel, hours: XS.hours, sort: XS.sort }); store.set("lumenViews", JSON.stringify(v.slice(-20))); toast("View saved in this browser", "ok"); V.traces(new URLSearchParams()); };
  $("#xmine").onchange = () => { const v = myViews()[$("#xmine").value]; if (!v) return; Object.assign(XS, { query: v.query, sel: v.sel || {}, hours: v.hours, sort: v.sort || "time" }); V.traces(new URLSearchParams()); };
  $("#xall").onchange = () => { $$("[data-pick]").forEach(c => { c.checked = $("#xall").checked; c.checked ? XS.picked.add(c.dataset.pick) : XS.picked.delete(c.dataset.pick); }); picked(); };
  bindQueueMenu("xq-menu", () => [...XS.picked], "trace");
  $("#more").onclick = () => { offset += 50; load(true); };
  $("#tick").onclick = async () => { const r = await api("/api/sim/tick", { body: { project: P(), n: 20 } }); toast(`+${r.added} traces (current production prompts)`, "ok"); reload(); refreshStatus(); };
  bindExport("x-export", fmt => `/api/traces/export?${xParams({ fmt })}`);
  await reload();
};

/* Export the rows the current filters show (up to 10,000) as CSV or JSON. */
const exportMenu = id => `<details class="menu" id="${id}"><summary class="btn sm">⇩ Export</summary><div class="menu-pop"><button type="button" data-xf="csv">CSV (spreadsheet)</button><button type="button" data-xf="json">JSON</button></div></details>`;
function bindExport(id, urlFor) {
  $$(`#${id} [data-xf]`).forEach(b => b.onclick = () => {
    const a = document.createElement("a"); a.href = urlFor(b.dataset.xf); a.download = ""; document.body.appendChild(a); a.click(); a.remove();
    $(`#${id}`).open = false; toast("Download started (at most 10,000 rows)", "ok");
  });
}

/* ------------------------------------------------------------------ Observations: every step of every trace */
const OS = { q: "", query: "", hours: 24, sel: {}, sort: "time", list: [] };
const OBS_FACETS = { type: "Type", name: "Name", model: "Model", status: "Status", environment: "Environment" };
const OBS_PARAM = { type: "types", name: "names", model: "models", status: "statuses", environment: "environments" };
function oParams(extra = {}) {
  const p = new URLSearchParams({ project: P(), ...extra });
  if (OS.q.trim()) p.set("q", OS.q.trim());
  if (OS.query.trim()) p.set("query", OS.query.trim());
  if (OS.hours) p.set("hours", OS.hours);
  Object.entries(OS.sel).forEach(([k, v]) => v.length && p.set(OBS_PARAM[k], v.join(",")));
  return p;
}
V.observations = async (q) => {
  if (q.get("type")) OS.sel = { type: [q.get("type")] };
  let offset = 0;
  view().innerHTML = `<h1>Observations</h1><p class="sub">Every step inside every trace in one table: model calls (generations), retrievals, tool calls, agent steps and guardrails. Filter to e.g. all LLM calls of one model, then sort by cost or latency.</p>
  <div class="xq"><input id="oq" value="${esc(OS.q)}" placeholder="Search step names, inputs, outputs or trace ids" aria-label="Search observations">
    <input id="otq" value="${esc(OS.query)}" placeholder="Trace filter, e.g. env:production tag:enterprise" aria-label="Trace filter" style="max-width:300px">
    <select id="oh" aria-label="Time range">${[[1, "Last hour"], [6, "Last 6 h"], [24, "Last 24 h"], [168, "Last 7 days"], [0, "All time"]].map(([v, l]) => `<option value="${v}" ${Number(OS.hours) === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
  <div class="row xviews">${[["All", ""], ["Generations (LLM calls)", "llm"], ["Retrievals", "retrieval"], ["Tools", "tool"], ["Agents", "agent"]].map(([l, t]) => `<button type="button" class="btn sm ${(OS.sel.type || []).join() === t ? "on" : ""}" data-otype="${t}">${l}</button>`).join("")}
    <span class="flex1"></span><label class="small muted">Sort <select id="osort"><option value="time">newest</option><option value="latency">slowest</option><option value="cost">most expensive</option><option value="tokens">most tokens</option></select></label></div>
  <div class="xlay"><aside class="card facets" id="ofacets" aria-label="Filters"><div class="muted small">Loading filters…</div></aside>
    <div class="xmain"><div class="card"><div class="row xbulk"><span class="small muted" id="ocnt"></span><span class="flex1"></span>${exportMenu("o-export")}</div>
      <div class="tbl-wrap"><table class="xt"><thead><tr><th>Start</th><th>Type</th><th>Name</th><th>Trace</th><th>Model</th><th>Env</th><th class="num">Latency</th><th class="num">Tokens</th><th class="num">Cost</th><th>Status</th><th>Input</th></tr></thead><tbody id="orows"></tbody></table></div>
      <div class="row mt"><span class="flex1"></span><button class="btn sm" id="omore">Load more</button></div></div></div></div>`;
  $("#osort").value = OS.sort;
  const facetsLoad = async () => {
    const f = await api(`/api/observations/facets?${oParams()}`);
    $("#ofacets").innerHTML = `<div class="row" style="justify-content:space-between"><b>Filters</b><span class="small muted">none ticked = all</span></div>` +
      Object.keys(OBS_FACETS).map(k => `<details class="fg" open><summary>${OBS_FACETS[k]}</summary>${(f[k] || []).map(x => `<label class="fv"><input type="checkbox" data-ok="${k}" value="${esc(x.value)}" ${(OS.sel[k] || []).includes(String(x.value)) ? "checked" : ""}><span>${k === "type" ? `${TYPE_ICO[x.value] || "↔"} ` : ""}${k === "model" ? mdl(x.value) : esc(x.value)}</span><span class="fn">${Number(x.n).toLocaleString()}</span></label>`).join("") || '<div class="small muted">–</div>'}</details>`).join("");
    $$("[data-ok]").forEach(c => c.onchange = () => { OS.sel[c.dataset.ok] = $$(`[data-ok="${c.dataset.ok}"]`).filter(x => x.checked).map(x => x.value); reload(); });
  };
  const load = async append => {
    const d = await api(`/api/observations?${oParams({ limit: 50, offset, sort: OS.sort })}`);
    const h = d.items.map(s => `<tr class="click" data-obs="${esc(s.trace_id)}" data-sid="${esc(s.id)}"><td class="small nowrap">${esc(when(s.trace_ts))}${s.start_ms ? ` <span class="muted">+${ms(s.start_ms)}</span>` : ""}</td>
      <td class="small nowrap">${TYPE_ICO[s.type] || "↔"} ${esc(s.type)}</td><td>${esc(s.name)}</td><td class="small">${esc(s.trace_name)}</td><td class="small nowrap">${s.model ? mdl(s.model) : "–"}</td><td class="small">${esc(s.environment)}</td>
      <td class="num ${durCls(s.latency_ms)}">${ms(s.latency_ms)}</td><td class="num">${(s.tokens_in || 0) + (s.tokens_out || 0) || "–"}</td><td class="num">${s.cost ? usd(s.cost) : "–"}</td>
      <td class="small">${s.status === "error" ? badge("error", "b-bad") : badge("ok", "b-ok")}</td><td class="small muted clip">${esc(s.input)}</td></tr>`).join("");
    $("#orows").innerHTML = append ? $("#orows").innerHTML + h : (h || `<tr><td colspan="11" class="empty">No steps match. Try a wider time range or clear the filters.</td></tr>`);
    $("#ocnt").textContent = `${Math.min(offset + d.items.length, d.total).toLocaleString()} of ${d.total.toLocaleString()} observations`; $("#omore").disabled = offset + d.items.length >= d.total;
    $$("[data-obs]").forEach(r => r.onclick = () => { XS.list = [...new Set($$("[data-obs]").map(x => x.dataset.obs))]; TV.node = r.dataset.sid; TV.keepNode = true; traceDrawer(r.dataset.obs); });
  };
  const reload = async () => {
    offset = 0; $$("[data-otype]").forEach(b => b.classList.toggle("on", (OS.sel.type || []).join() === b.dataset.otype));
    try { await Promise.all([load(), facetsLoad()]); } catch (e) { $("#orows").innerHTML = `<tr><td colspan="11" class="bad-t">${esc(e.message)}</td></tr>`; }
  };
  const typed = (el, key) => { el.oninput = () => { clearTimeout(V._q); V._q = setTimeout(() => { OS[key] = el.value; reload(); }, 500); }; };
  typed($("#oq"), "q"); typed($("#otq"), "query");
  $("#oh").onchange = () => { OS.hours = Number($("#oh").value); reload(); };
  $("#osort").onchange = () => { OS.sort = $("#osort").value; reload(); };
  $$("[data-otype]").forEach(b => b.onclick = () => { OS.sel.type = b.dataset.otype ? [b.dataset.otype] : []; reload(); });
  $("#omore").onclick = () => { offset += 50; load(true); };
  bindExport("o-export", fmt => `/api/observations/export?${oParams({ fmt })}`);
  await reload();
};

/* ------------------------------------------------------------------ Trace viewer: step tree + details */
const TYPE_ICO = { llm: "✦", retrieval: "⌕", tool: "⚒", chain: "⛓", agent: "◈", embedding: "≋", guardrail: "⛨", span: "↔" };
const TV = { d: null, node: "__trace", tab: "preview", fmt: "pretty", dss: null, mode: "tree" };
const durCls = v => v > 6000 ? "bad-t" : v > 2000 ? "warn-t" : "muted";
function jsonView(v, depth = 0) {
  if (v === null) return '<span class="j-null">null</span>';
  if (Array.isArray(v) || typeof v === "object") {
    const keys = Array.isArray(v) ? v.map((_, i) => i) : Object.keys(v);
    if (!keys.length) return Array.isArray(v) ? "[ ]" : "{ }";
    const [o, c] = Array.isArray(v) ? ["[", "]"] : ["{", "}"];
    return `<details class="j" ${depth < 3 ? "open" : ""}><summary>${o} <span class="muted small">${keys.length} item${keys.length > 1 ? "s" : ""}</span> ${c}</summary>${keys.map(k => `<div class="j-row"><span class="j-k">${esc(k)}:</span> ${jsonView(v[k], depth + 1)}</div>`).join("")}</details>`;
  }
  if (typeof v === "string") return `<span class="j-s">"${piiMark(v)}"</span>`;
  return `<span class="j-n">${esc(String(v))}</span>`;
}
function textOrJson(t, mode) {
  if (t === null || t === undefined || t === "") return '<div class="txt muted small">empty</div>';
  let j = null;
  if (typeof t !== "string") j = t; else if (/^\s*[[{]/.test(t)) { try { j = JSON.parse(t); } catch { /* plain text */ } }
  if (mode === "json") return `<pre class="txt">${esc(j !== null ? JSON.stringify(j, null, 2) : JSON.stringify(t))}</pre>`;
  return j !== null ? `<div class="txt jv">${jsonView(j)}</div>` : `<div class="txt">${piiMark(t)}</div>`;
}
function spanTree(t, spans) {
  const ids = new Set(spans.map(s => s.id)), kids = {};
  spans.forEach(s => { const k = s.parent_id && ids.has(s.parent_id) ? s.parent_id : "__root"; (kids[k] = kids[k] || []).push(s); });
  const node = (s, depth) => `<button type="button" class="tn ${TV.node === s.id ? "on" : ""} ${s.status === "error" ? "err" : ""}" data-node="${esc(s.id)}" style="--d:${depth}">
      <span class="tn-ico" title="${esc(s.type)}">${TYPE_ICO[s.type] || "↔"}</span><span class="tn-name">${esc(s.name)}</span><span class="tn-dur ${durCls(s.latency_ms)}">${ms(s.latency_ms)}</span></button>` +
    (kids[s.id] || []).map(c => node(c, depth + 1)).join("");
  return `<button type="button" class="tn ${TV.node === "__trace" ? "on" : ""} ${t.status === "error" ? "err" : ""}" data-node="__trace" style="--d:0"><span class="tn-ico">◉</span><span class="tn-name"><b>${esc(t.name)}</b></span><span class="tn-dur ${durCls(t.latency_ms)}">${ms(t.latency_ms)}</span></button>` +
    (kids.__root || []).map(s => node(s, 1)).join("");
}
/* Steps in the order they appear in the tree (parents before children, siblings by start time), with their depth. */
function spanOrder(spans) {
  const ids = new Set(spans.map(s => s.id)), kids = {}, out = [];
  spans.forEach(s => { const k = s.parent_id && ids.has(s.parent_id) ? s.parent_id : "__root"; (kids[k] = kids[k] || []).push(s); });
  Object.values(kids).forEach(l => l.sort((a, b) => (a.start_ms || 0) - (b.start_ms || 0)));
  const walk = (s, depth) => { out.push({ s, depth }); (kids[s.id] || []).forEach(c => walk(c, depth + 1)); };
  (kids.__root || []).forEach(s => walk(s, 1));
  return { out, kids };
}
const TYPE_COLOR = { llm: "#7c6cf0", retrieval: "#2f9e8f", tool: "#d9822b", agent: "#4b5bd6", chain: "#8a8f98", guardrail: "#c2410c", embedding: "#0ea5e9", span: "#8a8f98" };
/* Timeline: one bar per step on a shared time axis, so waits and parallel calls are visible at a glance. */
function spanTimeline(t, spans) {
  const { out } = spanOrder(spans);
  const total = Math.max(t.latency_ms || 0, 1, ...spans.map(s => (s.start_ms || 0) + (s.latency_ms || 0)));
  const ticks = [0, .25, .5, .75, 1].map(f => `<span style="left:${f * 100}%">${ms(total * f)}</span>`).join("");
  const row = (id, name, ico, depth, start, len, cls, color) => `<button type="button" class="tl ${TV.node === id ? "on" : ""} ${cls}" data-node="${esc(id)}">
      <span class="tl-name" style="padding-left:${depth * 10}px">${ico} ${name}</span>
      <span class="tl-track"><i style="left:${start / total * 100}%;width:${Math.max(0.6, len / total * 100)}%;background:${color}"></i><em style="left:min(${(start + len) / total * 100}%, calc(100% - 48px))">${ms(len)}</em></span></button>`;
  return `<div class="tl-axis"><span></span><span class="tl-ticks">${ticks}</span></div>` +
    row("__trace", `<b>${esc(t.name)}</b>`, "◉", 0, 0, t.latency_ms || total, t.status === "error" ? "err" : "", "var(--faint)") +
    out.map(({ s, depth }) => row(s.id, esc(s.name), TYPE_ICO[s.type] || "↔", depth, s.start_ms || 0, s.latency_ms || 0, s.status === "error" ? "err" : "", TYPE_COLOR[s.type] || "#8a8f98")).join("");
}
/* Agent graph: the steps as a flow from start to end. Steps with the same name are one node, so loops and repeated tool calls show as one box with a count. */
function spanGraph(t, spans) {
  const { kids } = spanOrder(spans);
  const nodes = new Map([["__start__", { id: "__start__", label: "start", type: "start", n: 0 }]]), edges = new Map();
  const key = s => `${s.type}:${s.name}`;
  spans.forEach(s => { const k = key(s); const n = nodes.get(k) || { id: k, label: s.name, type: s.type, n: 0, ms: 0, err: 0, first: s.id }; n.n++; n.ms += s.latency_ms || 0; n.err += s.status === "error"; nodes.set(k, n); });
  nodes.set("__end__", { id: "__end__", label: "end", type: "end", n: 0 });
  const edge = (a, b) => { if (a === b) return; const k = `${a}→${b}`; edges.set(k, { a, b, n: (edges.get(k) || { n: 0 }).n + 1 }); };
  const roots = kids.__root || [];
  if (!roots.length) edge("__start__", "__end__");
  // within each parent: parent → first child, then child → next child; the last step to finish → end
  roots.forEach((s, i) => edge(i ? key(roots[i - 1]) : "__start__", key(s)));
  Object.entries(kids).forEach(([pid, list]) => { if (pid === "__root") return; const p = spans.find(s => s.id === pid); list.forEach((c, i) => edge(i ? key(list[i - 1]) : key(p), key(c))); });
  const leaves = spans.filter(s => !kids[s.id]).sort((a, b) => ((a.start_ms || 0) + (a.latency_ms || 0)) - ((b.start_ms || 0) + (b.latency_ms || 0)));
  if (leaves.length) edge(key(leaves[leaves.length - 1]), "__end__");
  // layers: longest path from start, ignoring edges that go back up (loops)
  const level = new Map([["__start__", 0]]), order = [...nodes.keys()];
  for (let pass = 0; pass < order.length; pass++) {
    let changed = false;
    edges.forEach(e => { if (!level.has(e.a)) return; const want = level.get(e.a) + 1; if (want > (level.get(e.b) ?? -1) && want < order.length) { level.set(e.b, want); changed = true; } });
    if (!changed) break;
  }
  order.forEach(k => level.has(k) || level.set(k, 1));
  const rowsBy = {}; order.forEach(k => (rowsBy[level.get(k)] = rowsBy[level.get(k)] || []).push(k));
  const W = 300, NH = 40, GAP = 34, pos = new Map();
  Object.entries(rowsBy).forEach(([lv, ks]) => ks.forEach((k, i) => { const nw = Math.min(220, (W - 10 * (ks.length - 1)) / ks.length); pos.set(k, { x: (W - (nw * ks.length + 10 * (ks.length - 1))) / 2 + i * (nw + 10), y: 10 + Number(lv) * (NH + GAP), w: nw }); }));
  const H = 20 + (Math.max(...[...pos.values()].map(p => p.y)) + NH);
  let svg = `<svg class="ag" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Agent graph"><defs><marker id="ah" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="var(--muted)"/></marker></defs>`;
  edges.forEach(e => {
    const A = pos.get(e.a), B = pos.get(e.b), x1 = A.x + A.w / 2, x2 = B.x + B.w / 2;
    const d = B.y > A.y ? `M${x1},${A.y + NH} C${x1},${A.y + NH + GAP / 2} ${x2},${B.y - GAP / 2} ${x2},${B.y - 2}` : `M${A.x + A.w},${A.y + NH / 2} C${W + 4},${A.y + NH / 2} ${W + 4},${B.y + NH / 2} ${B.x + B.w},${B.y + NH / 2}`;
    svg += `<path d="${d}" fill="none" stroke="var(--muted)" stroke-width="1.3" ${B.y > A.y ? "" : 'stroke-dasharray="4 3"'} marker-end="url(#ah)"/>`;
    if (e.n > 1) svg += `<text x="${(x1 + x2) / 2 + 6}" y="${(A.y + NH + B.y) / 2 + 3}" class="ag-n">×${e.n}</text>`;
  });
  nodes.forEach(n => {
    const p = pos.get(n.id), term = n.type === "start" || n.type === "end", sel = n.first && TV.node === n.first;
    svg += `<g class="ag-node ${term ? "term" : ""} ${sel ? "on" : ""}" ${n.first ? `data-node="${esc(n.first)}" tabindex="0"` : ""}><rect x="${p.x}" y="${p.y}" width="${p.w}" height="${NH}" rx="${term ? NH / 2 : 7}" ${term ? "" : `style="stroke:${n.err ? "var(--bad)" : TYPE_COLOR[n.type] || "#8a8f98"}"`}/>
      <text x="${p.x + p.w / 2}" y="${p.y + (term ? 24 : 17)}" text-anchor="middle" class="ag-l">${term ? n.label : `${TYPE_ICO[n.type] || "↔"} ${esc(n.label.length > 26 ? n.label.slice(0, 25) + "…" : n.label)}`}</text>
      ${term ? "" : `<text x="${p.x + p.w / 2}" y="${p.y + 32}" text-anchor="middle" class="ag-s">${esc(n.type)}${n.n > 1 ? ` ×${n.n}` : ""} · ${ms(n.ms)}${n.err ? ` · ${n.err} failed` : ""}</text>`}</g>`;
  });
  return svg + "</svg><p class=\"small muted\">Click a box to open that step. Steps that repeat show as one box with a count; dashed arrows go back to an earlier step.</p>";
}
async function traceDrawer(id) {
  try {
    const [d, dss] = await Promise.all([api(`/api/traces/${encodeURIComponent(id)}`), TV.dss ? TV.dss : api(`/api/datasets?project=${P()}`).catch(() => []), scoreConfigs().catch(() => [])]);
    Object.assign(TV, { d, dss, node: TV.keepNode || (TV.d && TV.d.trace.id === id) ? TV.node : "__trace", keepNode: false });
    if (!($("#drawer").classList.contains("on") && $("#tv"))) openDrawer('<div id="tv"></div>', true);
    renderTV();
  } catch (e) { toast(e.message, "bad"); }
}
function renderTV() {
  const d = TV.d, t = d.trace, idx = XS.list.indexOf(t.id), sp = TV.node === "__trace" ? null : d.spans.find(s => s.id === TV.node);
  const failed = d.evals.filter(e => !e.passed).length, rev = d.review && d.review.status === "pending";
  const chip = (l, v, attr = "") => v === null || v === undefined || v === "" ? "" : `<span class="kv" ${attr}>${l}: <b>${v}</b></span>`;
  $("#tv").innerHTML = `<div class="tv-head"><span class="badge b-info">Trace</span><b class="mono">${esc(t.name)}</b><span class="hash clip">${esc(t.id)}</span><span class="flex1"></span>
      <button type="button" class="icon-btn" id="tv-copy" title="Copy trace id">⧉</button>
      <button type="button" class="icon-btn" id="tv-prev" ${idx > 0 ? "" : "disabled"} title="Previous trace (K)">↑ K</button><button type="button" class="icon-btn" id="tv-next" ${idx >= 0 && idx < XS.list.length - 1 ? "" : "disabled"} title="Next trace (J)">↓ J</button></div>
    <div class="tv ${TV.mode !== "tree" ? "wide" : ""}"><nav class="tv-tree" aria-label="Steps"><div class="seg mini tv-mode">${[["tree", "Tree"], ["timeline", "Timeline"], ["graph", "Agent graph"]].map(([k, l]) => `<button type="button" class="${TV.mode === k ? "on" : ""}" data-mode="${k}">${l}</button>`).join("")}</div>
      ${TV.mode === "timeline" ? spanTimeline(t, d.spans) : TV.mode === "graph" ? spanGraph(t, d.spans) : spanTree(t, d.spans)}</nav>
    <section class="tv-detail"><h2>${sp ? `${esc(sp.name)} ${badge(sp.type, "b-mute")}` : esc(t.name)}</h2>
      <div class="row tv-actions"><button type="button" class="btn sm" id="tv-annot">✎ Annotate</button><button type="button" class="btn sm" id="tv-review" ${rev ? "disabled" : ""}>${rev ? "In the review queue" : "Send to review"}</button>${queueMenu("tv-qm")}
        <select id="dsel" aria-label="Dataset">${(TV.dss || []).map(x => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("")}</select><button type="button" class="btn sm" id="todata">Add to dataset</button></div>
      <p class="small muted">${esc(when(t.ts))}${sp && sp.start_ms ? ` · starts at +${ms(sp.start_ms)}` : ""}</p>
      <div class="kvs">${chip("Latency", ms(sp ? sp.latency_ms : t.latency_ms))}${chip("Status", st(sp ? sp.status : t.status))}${chip("Model", mdl(sp ? sp.model : t.model))}
        ${!sp ? chip("Env", esc((t.metadata || {}).environment || "default")) + chip("Release", esc((t.metadata || {}).release || "")) + chip("Tags", (t.tags || []).map(x => esc(x)).join(", ")) : ""}
        ${!sp ? chip("Session",t.session_id ? `<a href="#" data-session="${esc(t.session_id)}">${esc(t.session_id)}</a>` : "") + chip("User", t.user_id ? `<a href="#" data-user="${esc(t.user_id)}">${esc(t.user_id)}</a>` : "") : ""}
        ${chip("Prompt", t.prompt_name ? `${esc(t.prompt_name)} v${esc(t.prompt_version || "–")}` : "")}${chip("Tokens", sp ? `${sp.tokens_in || 0}/${sp.tokens_out || 0}` : `${t.tokens_in}/${t.tokens_out}`)}${chip("Cost", usd(sp ? sp.cost : t.cost))}${!sp && t.redactions ? chip("Masked", t.redactions) : ""}</div>
      <div class="row tabs2" role="tablist">${[["preview", "Preview"], ["checks", `Checks${failed ? ` (${failed} failed)` : ""}`], ["scores", `Scores (${d.scores.length})`], ["comments", `Comments (${(d.comments || []).length})`], ["json", "JSON"]].map(([k, l]) => `<button type="button" role="tab" class="tab ${TV.tab === k ? "on" : ""}" data-tab="${k}" aria-selected="${TV.tab === k}">${l}</button>`).join("")}
        <span class="flex1"></span>${TV.tab === "preview" ? `<span class="seg mini"><button type="button" class="${TV.fmt === "pretty" ? "on" : ""}" data-fmt="pretty">Formatted</button><button type="button" class="${TV.fmt === "json" ? "on" : ""}" data-fmt="json">JSON</button></span>` : ""}</div>
      <div id="tv-body"></div></section></div>`;
  renderTVBody(sp);
  $$("[data-node]").forEach(b => { b.onclick = () => { TV.node = b.dataset.node; renderTV(); }; b.onkeydown = e => { if (e.key === "Enter") b.onclick(); }; });
  $$("[data-mode]").forEach(b => b.onclick = () => { TV.mode = b.dataset.mode; renderTV(); });
  $$("[data-tab]").forEach(b => b.onclick = () => { TV.tab = b.dataset.tab; renderTV(); });
  $$("[data-fmt]").forEach(b => b.onclick = () => { TV.fmt = b.dataset.fmt; renderTV(); });
  bindQueueMenu("tv-qm", () => [t.id], "trace");
  $("#tv-copy").onclick = () => copyText(t.id);
  $("#tv-prev").onclick = () => tvStep(-1); $("#tv-next").onclick = () => tvStep(1);
  $("#tv-annot").onclick = () => { TV.tab = "scores"; renderTV(); const c = $("#sc-comment"); if (c) c.focus(); };
  $("#tv-review").onclick = async () => { const by = needName(); if (!by) return; try { await api("/api/review", { body: { project: P(), trace_ids: [t.id], reason: "Sent from the trace view", by } }); toast("Added to the review queue", "ok"); refreshStatus(); traceDrawer(t.id); } catch (e) { toast(e.message, "bad"); } };
  $("#todata").onclick = async () => { const by = needName(); if (!by) return; try { const r = await api(`/api/datasets/${$("#dsel").value}/items`, { body: { trace_ids: [t.id], by } }); toast(r.ok ? "Added to dataset (signed in the audit log)" : r.reasons.join("; "), r.ok ? "ok" : "bad"); } catch (e) { toast(e.message, "bad"); } };
}
function renderTVBody(sp) {
  const d = TV.d, t = d.trace, obj = sp || t, el = $("#tv-body");
  if (TV.tab === "preview") {
    el.innerHTML = `<h3 class="mt">Input</h3>${textOrJson(obj.input, TV.fmt)}<h3>Output</h3>${sp && sp.error ? `<div class="find fail">${esc(sp.error)}</div>` : ""}${textOrJson(obj.output, TV.fmt)}
      ${!sp && t.metadata && Object.keys(t.metadata).length ? `<h3>Metadata</h3>${textOrJson(t.metadata, TV.fmt)}` : ""}${sp && sp.attrs && Object.keys(sp.attrs).length ? `<h3>Attributes</h3>${textOrJson(sp.attrs, TV.fmt)}` : ""}`;
  } else if (TV.tab === "checks") {
    el.innerHTML = `${sp ? '<p class="small muted">Checks run on the whole trace.</p>' : ""}${d.evals.map(e => `<div class="find ${e.passed ? "pass" : "fail"}">${badge(e.passed ? "pass" : "fail", e.passed ? "b-ok" : "b-bad")} <b>${esc(e.evaluator)}</b> ${fmt(e.score, 2)} <span class="small muted">${esc(e.detail)}</span></div>`).join("") || '<p class="muted small">No checks ran.</p>'}
      ${d.causes.map(c => `<div class="find fail mt"><b>Likely cause: ${esc(DIM_LABEL[c.cause.dimension] || c.cause.dimension)} ${esc(c.cause.value)}</b>
        <p class="small">${esc(META.metrics[c.metric] || c.metric)} was ${fmt(c.cause.window_value, 3)} for this group vs ${fmt(c.cause.others_value, 3)} for everything else; ${pct(c.cause.share * 100, 0)} of traffic. Confidence ${pct(c.cause.confidence * 100, 0)}.</p>
        ${c.incident ? `<p class="small">Incident: ${esc(c.incident.title)} ${st(c.incident.status)} · <a href="#/approvals">review the proposed fix →</a></p>` : ""}</div>`).join("")}`;
  } else if (TV.tab === "scores") {
    const cfgs = (CFG.list || []).filter(c => !c.archived);
    el.innerHTML = `${d.scores.map(s => `<div class="find ${s.string_value !== null && s.string_value !== undefined && s.data_type === "CATEGORICAL" ? "" : s.value >= 0.5 ? "pass" : "fail"}"><b>${esc(s.name)}</b> ${s.string_value ? `<b>${esc(s.string_value)}</b>` : fmt(s.value, 2)} ${badge({ human: "person", eval: "evaluator" }[s.source] || "your app", "b-mute")}${s.queue_id ? ` ${badge("from a queue", "b-mute")}` : ""} <span class="small muted">${esc(s.created_by)} · ${esc(when(s.created_at))}</span>${s.comment ? `<div class="small">${esc(s.comment)}</div>` : ""}</div>`).join("") || '<p class="muted small">No scores yet.</p>'}
      <div class="card tight mt"><h3>Annotate</h3>
        <div class="qf"><b>human_review</b> <span class="small muted">quick verdict</span><div class="row mt-s"><button type="button" class="btn good" data-sv="1">👍 Good</button><button type="button" class="btn danger" data-sv="0">👎 Bad</button></div></div>
        ${cfgs.map(c => `<div class="qf"><div class="row" style="justify-content:space-between"><b>${esc(c.name)}</b><span class="small muted">${cfgTypeLabel[c.data_type]}${c.data_type === "NUMERIC" ? ` ${esc(rangeText(c))}` : ""}</span></div><div class="row mt-s">${cfgInput(c, null)}${c.data_type === "NUMERIC" ? `<button type="button" class="btn sm" data-numsave="${esc(c.id)}">Save</button>` : ""}</div></div>`).join("")}
        <textarea id="sc-comment" class="mt" placeholder="Comment (optional, saved with the next score you give): what is wrong, what the answer should say…"></textarea>
        <p class="small muted">Each click saves a score. Add score types under <a href="#/scores?tab=configs">Scores → Configs</a>.</p></div>`;
    const save = async (body) => { const by = needName(); if (!by) return;
      try { const r = await api("/api/scores", { body: { project: P(), trace_id: t.id, comment: $("#sc-comment").value, by, ...body } });
        toast(r.reviewed ? "Saved, and marked reviewed" : "Score saved", "ok"); refreshStatus(); traceDrawer(t.id); } catch (e) { toast(e.message, "bad"); } };
    $$("[data-sv]").forEach(b => b.onclick = () => save({ name: "human_review", value: Number(b.dataset.sv) }));
    $$(".cfg-cats", el).forEach(g => $$("[data-cat]", g).forEach(b => b.onclick = () => save({ config_id: g.dataset.cfg, name: cfgs.find(c => c.id === g.dataset.cfg).name, value: b.dataset.cat })));
    $$("[data-numsave]", el).forEach(b => b.onclick = () => { const i = $(`.cfg-num[data-cfg="${b.dataset.numsave}"]`, el); if (i.value === "") return toast("Type a number", "bad"); save({ config_id: b.dataset.numsave, name: cfgs.find(c => c.id === b.dataset.numsave).name, value: Number(i.value) }); });
  } else if (TV.tab === "comments") {
    const cs = d.comments || [];
    el.innerHTML = `${cs.map(x => `<div class="cmt"><div class="small"><b>${esc(x.created_by)}</b> <span class="muted">${esc(when(x.created_at))}</span></div><div>${esc(x.text)}</div></div>`).join("") || '<p class="muted small mt">No comments yet. Leave a note for your team: what went wrong, who is looking at it.</p>'}
      <textarea id="cm-text" class="mt" placeholder="Add a comment… (personal data is masked before it is stored)" aria-label="Comment"></textarea>
      <button type="button" class="btn primary mt" id="cm-save">Comment</button>`;
    $("#cm-save").onclick = async () => { const by = needName(); if (!by) return;
      try { await api("/api/comments", { body: { project: P(), trace_id: t.id, text: $("#cm-text").value, by } }); toast("Comment added", "ok"); traceDrawer(t.id); } catch (e) { toast(e.message, "bad"); } };
  } else {
    el.innerHTML = `<pre class="txt tall">${esc(JSON.stringify(sp || { ...t, spans: d.spans.length, scores: d.scores }, null, 2))}</pre>`;
  }
}
function tvStep(dir) {
  if (!TV.d) return;
  const i = XS.list.indexOf(TV.d.trace.id) + dir;
  if (i >= 0 && i < XS.list.length) { TV.node = "__trace"; traceDrawer(XS.list[i]); }
}

/* ------------------------------------------------------------------ Sessions */
const dur = s => s === null || s === undefined ? "–" : s < 60 ? `${s} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
const fbText = f => f ? `${f.avg >= 0.5 ? "👍" : "👎"} ${pct(f.avg * 100, 0)} of ${f.n}` : '<span class="muted">–</span>';
V.sessions = async (q) => {
  let offset = 0, query = q.get("q") || "";
  view().innerHTML = `<h1>Sessions</h1><p class="sub">One row per conversation: every message a user exchanged with your bot in one sitting. Open one to read it like a chat.</p>
  <div class="card"><div class="row"><input id="sq" value="${esc(query)}" placeholder="Search session or user id" style="flex:1;min-width:200px" aria-label="Search sessions"></div>
  <div class="tbl-wrap mt"><table><thead><tr><th>Session</th><th>User</th><th class="num">Messages</th><th>Last message</th><th class="num">Duration</th><th class="num">Cost</th><th class="num">Problems</th><th>User feedback</th></tr></thead><tbody id="rows"></tbody></table></div>
  <div class="row mt"><span class="small muted" id="cnt"></span><span class="flex1"></span><button class="btn sm" id="more">Load more</button></div></div>`;
  const load = async append => {
    const d = await api(`/api/sessions?${new URLSearchParams({ project: P(), q: query, limit: 50, offset })}`);
    const h = d.items.map(s => `<tr class="click" data-session="${esc(s.id)}"><td class="mono">${esc(s.id)}</td><td class="small">${esc(s.user_id || "–")}</td><td class="num">${s.traces}</td><td class="small">${esc(when(s.ended))}</td><td class="num">${dur(s.duration_s)}</td><td class="num">${usd(s.cost)}</td>
      <td class="num ${s.failed + s.errors ? "bad-t" : ""}">${s.failed + s.errors || "–"}</td><td class="small">${fbText(s.feedback)}</td></tr>`).join("");
    $("#rows").innerHTML = append ? $("#rows").innerHTML + h : h || '<tr><td colspan="8" class="empty">No sessions. Send session_id with your traces to group them.</td></tr>';
    $("#cnt").textContent = `${Math.min(offset + d.items.length, d.total)} of ${d.total} sessions`; $("#more").disabled = offset + d.items.length >= d.total;
  };
  $("#sq").oninput = () => { clearTimeout(V._q); V._q = setTimeout(() => { query = $("#sq").value.trim(); offset = 0; load(); }, 300); };
  $("#more").onclick = () => { offset += 50; load(true); };
  await load();
};
async function sessionDrawer(id) {
  try {
    const s = await api(`/api/sessions/${encodeURIComponent(id)}?project=${P()}`);
    XS.list = s.traces.map(t => t.id);
    openDrawer(`<h1 class="mono">${esc(s.id)}</h1><p class="sub">${s.users.map(u => `<a href="#" data-user="${esc(u)}">${esc(u)}</a>`).join(", ") || "no user"} · ${esc(when(s.started))} · ${dur(s.duration_s)}</p>
      <div class="grid g4">${kpi("Messages", s.traces.length, "")}${kpi("Problems", s.failed + s.errors, "failed checks or errors", s.failed + s.errors ? "bad-t" : "")}${kpi("Cost", usd(s.cost), `${s.tokens.toLocaleString()} tokens`)}${kpi("Feedback", s.traces.flatMap(t => t.scores).filter(x => x.name === "user_feedback").map(x => x.value >= 0.5 ? "👍" : "👎").join(" ") || "–", "from the user")}</div>
      <div class="convo mt">${s.traces.map(t => `<div class="msg me">${piiMark(t.input || "")}</div>
        <button type="button" class="msg bot ${t.status === "error" || t.eval_failed.length ? "flag" : ""}" data-trace="${esc(t.id)}"><span>${t.status === "error" ? '<span class="bad-t">No answer: the request failed.</span>' : piiMark(t.output || "")}</span>
          <span class="msg-meta">${esc(clock(t.ts))} · ${esc(t.name)} · ${ms(t.latency_ms)} ${t.eval_failed.map(e => badge(e, "b-bad")).join(" ")} ${scoreChips(t.scores)}</span></button>`).join("")}</div>
      <p class="small muted mt">Click an answer to open its trace.</p>`, true);
  } catch (e) { toast(e.message, "bad"); }
}

/* ------------------------------------------------------------------ Users */
V.users = async (q) => {
  let offset = 0, query = q.get("q") || "", sort = "last";
  view().innerHTML = `<h1>Users</h1><p class="sub">Everyone who used your bot: how much they use it, what it costs, how often it failed them and what they said.</p>
  <div class="card"><div class="row"><input id="uq" value="${esc(query)}" placeholder="Search user id" style="flex:1;min-width:200px" aria-label="Search users">
    <label class="small muted">Sort <select id="us"><option value="last">recently active</option><option value="failed">most problems</option><option value="cost">highest cost</option><option value="traces">most requests</option></select></label></div>
  <div class="tbl-wrap mt"><table><thead><tr><th>User</th><th>Last seen</th><th class="num">Sessions</th><th class="num">Requests</th><th class="num">Tokens</th><th class="num">Cost</th><th class="num">Problems</th><th>Feedback</th></tr></thead><tbody id="rows"></tbody></table></div>
  <div class="row mt"><span class="small muted" id="cnt"></span><span class="flex1"></span><button class="btn sm" id="more">Load more</button></div></div>`;
  const load = async append => {
    const d = await api(`/api/users?${new URLSearchParams({ project: P(), q: query, sort, limit: 50, offset })}`);
    const h = d.items.map(u => `<tr class="click" data-user="${esc(u.id)}"><td class="mono">${esc(u.id)}</td><td class="small">${esc(when(u.ended))}</td><td class="num">${u.sessions}</td><td class="num">${u.traces}</td><td class="num">${Number(u.tokens).toLocaleString()}</td><td class="num">${usd(u.cost)}</td>
      <td class="num ${u.failed + u.errors ? "bad-t" : ""}">${u.failed + u.errors ? `${u.failed + u.errors} <span class="small muted">(${pct(100 * (u.failed + u.errors) / u.traces, 0)})</span>` : "–"}</td><td class="small">${fbText(u.feedback)}</td></tr>`).join("");
    $("#rows").innerHTML = append ? $("#rows").innerHTML + h : h || '<tr><td colspan="8" class="empty">No users. Send user_id with your traces to see them here.</td></tr>';
    $("#cnt").textContent = `${Math.min(offset + d.items.length, d.total)} of ${d.total} users`; $("#more").disabled = offset + d.items.length >= d.total;
  };
  $("#uq").oninput = () => { clearTimeout(V._q); V._q = setTimeout(() => { query = $("#uq").value.trim(); offset = 0; load(); }, 300); };
  $("#us").onchange = () => { sort = $("#us").value; offset = 0; load(); };
  $("#more").onclick = () => { offset += 50; load(true); };
  await load();
};
async function userDrawer(id) {
  try {
    const u = await api(`/api/users/${encodeURIComponent(id)}?project=${P()}`);
    openDrawer(`<h1 class="mono">${esc(u.id)}</h1><p class="sub">First seen ${esc(when(u.started))} · last seen ${esc(when(u.ended))}</p>
      <div class="grid g4">${kpi("Requests", u.traces, `${u.sessions} sessions`)}${kpi("Problems", u.failed + u.errors, pct(100 * (u.failed + u.errors) / u.traces, 0) + " of requests", u.failed + u.errors ? "bad-t" : "")}${kpi("Cost", usd(u.cost), `${Number(u.tokens).toLocaleString()} tokens`)}${kpi("Feedback", u.feedback ? pct(u.feedback.avg * 100, 0) : "–", u.feedback ? `👍 share of ${u.feedback.n} votes` : "no votes")}</div>
      <div class="row mt"><a class="btn" href="#/traces?query=${encodeURIComponent(`user:${u.id}`)}&hours=0">All traces of this user</a><a class="btn" href="#/traces?query=${encodeURIComponent(`user:${u.id} failed:any`)}&hours=0">Only the failed ones</a></div>
      <h3 class="mt">What they use</h3><table><tbody>${u.by_route.map(r => `<tr><td>${esc(r.name)}</td><td class="num">${r.traces}</td><td class="num ${r.failed ? "bad-t" : ""}">${r.failed} failed</td></tr>`).join("")}</tbody></table>
      <h3 class="mt">Sessions</h3><table><tbody>${u.sessions_list.map(s => `<tr class="click" data-session="${esc(s.id)}"><td class="mono">${esc(s.id)}</td><td class="small">${esc(when(s.ended))}</td><td class="num">${s.traces} msgs</td><td class="num ${s.failed + s.errors ? "bad-t" : ""}">${s.failed + s.errors} problems</td><td class="small">${fbText(s.feedback)}</td></tr>`).join("")}</tbody></table>
      ${u.comments.length ? `<h3 class="mt">What they said</h3>${u.comments.map(c => `<div class="find ${c.value >= 0.5 ? "pass" : "fail"} small">“${esc(c.comment)}” <span class="muted">· ${esc(when(c.created_at))}</span> <a href="#" data-trace="${esc(c.trace_id)}">trace</a></div>`).join("")}` : ""}`, true);
  } catch (e) { toast(e.message, "bad"); }
}

/* ------------------------------------------------------------------ Topics */
V.topics = async (q) => {
  const hours = Number(q.get("hours") || store.get("topicHours", 24)), route = q.get("route") || "";
  const d = await api(`/api/topics?${new URLSearchParams({ project: P(), hours, ...(route ? { route } : {}) })}`);
  const named = d.topics.filter(t => t.keyword), worst = [...named].sort((a, b) => b.fail_rate - a.fail_rate)[0], most = [...named].sort((a, b) => b.n - a.n)[0];
  const rate = r => `<span class="${r >= 0.2 ? "bad-t" : r >= 0.1 ? "warn-t" : "ok-t"}">${pct(r * 100, 0)}</span>`;
  view().innerHTML = `<h1>Topics</h1><p class="sub">What your users ask about, grouped automatically, and where the bot fails most. Worked out from the questions themselves, with no AI model involved.</p>
  <div class="row"><select id="th" aria-label="Time range">${[[6, "Last 6 h"], [24, "Last 24 h"], [168, "Last 7 days"], [0, "All time"]].map(([v, l]) => `<option value="${v}" ${hours === v ? "selected" : ""}>${l}</option>`).join("")}</select>
    <select id="tr" aria-label="Route"><option value="">all routes</option>${(OV ? OV.by_route : []).map(r => `<option ${route === r.value ? "selected" : ""}>${esc(r.value)}</option>`).join("")}</select>
    <span class="small muted">${d.traces.toLocaleString()} questions</span></div>
  ${most && worst ? `<div class="card mt insight"><b>Most asked:</b> “${esc(most.label)}” (${pct(most.share * 100, 0)} of questions). <b>Handled worst:</b> “${esc(worst.label)}”: ${pct(worst.fail_rate * 100, 0)} of these questions fail${worst.checks[0] ? `, mostly on ${esc(worst.checks[0].name)}` : ""}.</div>` : ""}
  <div class="card mt"><div class="tbl-wrap"><table><thead><tr><th>Topic</th><th>Volume</th><th class="num">Fail rate</th><th>Failing checks</th><th class="num">Slowest 5%</th><th>Feedback</th><th></th></tr></thead><tbody>
  ${d.topics.map((t, i) => `<tr><td><b>${esc(t.label)}</b><div class="small muted">${t.examples.map(x => `“${esc(x)}”`).join(" · ")}</div></td>
    <td style="min-width:120px"><div class="bar"><span style="width:${Math.max(2, t.share * 100 / Math.max(...d.topics.map(x => x.share)) * 100 / 100)}%"></span></div><span class="small muted">${t.n} · ${pct(t.share * 100, 0)}</span></td>
    <td class="num">${rate(t.fail_rate)}<div class="small muted">${t.problems} problems</div></td><td class="small">${t.checks.map(c => badge(`${c.name} ${c.n}`, "b-bad")).join(" ") || "–"}</td><td class="num">${ms(t.p95_latency_ms)}</td><td class="small">${t.feedback ? fbText(t.feedback) : "–"}</td>
    <td class="row" style="gap:6px;flex-wrap:nowrap">${t.keyword ? `<a class="btn sm" href="#/traces?query=${encodeURIComponent(`"${t.keyword}"${route ? ` name:${route}` : ""}`)}&hours=${hours}">Traces</a>` : ""}${t.failing_traces.length ? `<button type="button" class="btn sm" data-trev="${i}">Review failures</button>` : ""}</td></tr>`).join("") || '<tr><td colspan="7" class="empty">No questions in this range.</td></tr>'}</tbody></table></div></div>`;
  $("#th").onchange = () => { store.set("topicHours", $("#th").value); location.hash = `#/topics?hours=${$("#th").value}${route ? `&route=${encodeURIComponent(route)}` : ""}`; };
  $("#tr").onchange = () => { location.hash = `#/topics?hours=${hours}${$("#tr").value ? `&route=${encodeURIComponent($("#tr").value)}` : ""}`; };
  $$("[data-trev]").forEach(b => b.onclick = async () => { const t = d.topics[b.dataset.trev], by = needName(); if (!by) return;
    try { const r = await api("/api/review", { body: { project: P(), trace_ids: t.failing_traces, reason: `Topic: ${t.label}`, by } }); toast(`${r.added} failing answer(s) sent to Human review`, "ok"); refreshStatus(); } catch (e) { toast(e.message, "bad"); } });
};

/* ------------------------------------------------------------------ Score configs (shared by queues, the trace view and Scores) */
const CFG = { list: null, queues: null };
async function scoreConfigs(force) { if (!CFG.list || force) CFG.list = await api(`/api/score-configs?project=${P()}`); return CFG.list; }
const rangeText = c => c.min_value !== null || c.max_value !== null ? `${c.min_value ?? "−∞"} – ${c.max_value ?? "∞"}` : "any number";
const cfgTypeLabel = { NUMERIC: "number", CATEGORICAL: "categories", BOOLEAN: "true / false" };
/* One input for one score config: number box, or one button per category. cur = the current label or number. */
function cfgInput(c, cur) {
  if (c.data_type === "NUMERIC") return `<input type="number" step="any" class="cfg-num" data-cfg="${esc(c.id)}" ${c.min_value !== null ? `min="${c.min_value}"` : ""} ${c.max_value !== null ? `max="${c.max_value}"` : ""} value="${cur ?? ""}" placeholder="${esc(rangeText(c))}" aria-label="${esc(c.name)}">`;
  return `<span class="cfg-cats" data-cfg="${esc(c.id)}" role="group" aria-label="${esc(c.name)}">${(c.categories || []).map((k, j) => `<button type="button" class="chipbtn ${String(cur) === k.label ? "on" : ""}" data-cat="${esc(k.label)}" title="${j < 9 ? `key ${j + 1}` : ""}">${j < 9 ? `<kbd>${j + 1}</kbd> ` : ""}${esc(k.label)}</button>`).join("")}</span>`;
}
async function queueMenuFill(pop, idsFn, type = "trace") {
  const d = CFG.queues || (CFG.queues = await api(`/api/queues?project=${P()}`));
  pop.innerHTML = (type === "trace" ? `<button type="button" data-addq="default">Default review queue</button>` : "") +
    d.queues.map(x => `<button type="button" data-addq="${esc(x.id)}">${esc(x.name)}</button>`).join("") + `<a class="small" href="#/review" style="padding:6px 10px">Manage queues →</a>`;
  $$("[data-addq]", pop).forEach(b => b.onclick = async () => {
    const ids = idsFn(); if (!ids.length) return toast("Select some rows first", "bad");
    const by = needName(); if (!by) return;
    try {
      const r = b.dataset.addq === "default" ? await api("/api/review", { body: { project: P(), trace_ids: ids, reason: XS.query ? `Search: ${XS.query}` : "Added by hand", by } })
        : await api(`/api/queues/${b.dataset.addq}/items`, { body: { project: P(), object_type: type, ids, by } });
      toast(`${r.added} added to ${b.textContent}${r.already_queued ? ` (${r.already_queued} were already there)` : ""}`, "ok"); CFG.queues = null; refreshStatus();
      pop.closest("details").open = false;
    } catch (e) { toast(e.message, "bad"); }
  });
}
const queueMenu = id => `<details class="menu" id="${id}"><summary class="btn sm">Add to queue ▾</summary><div class="menu-pop"><span class="small muted" style="padding:6px 10px">Loading…</span></div></details>`;
function bindQueueMenu(id, idsFn, type) { const d = $(`#${id}`); if (d) d.ontoggle = () => d.open && queueMenuFill($(".menu-pop", d), idsFn, type); }

/* ------------------------------------------------------------------ Annotation queues */
V.review = async (q) => {
  const qid = q.get("queue");
  if (qid === "default") return legacyReview(q);
  if (qid) return queueWork(qid, q);
  const d = CFG.queues = await api(`/api/queues?project=${P()}`);
  const cfgName = id => (d.configs.find(c => c.id === id) || {}).name;
  view().innerHTML = `<h1>Annotation queues</h1><p class="sub">To-do lists for people. Each queue holds traces or whole conversations to score with a fixed set of score configs, one item after another, so ratings stay consistent and can be compared with your automatic evaluators (Scores → Analytics).</p>
  <div class="row"><span class="small muted">Add items from Tracing (tick rows → Add to queue), from a trace, or from a session.</span><span class="flex1"></span><a class="btn" href="#/scores?tab=configs">Score configs</a><button type="button" class="btn primary" id="newq">+ New queue</button></div>
  <div class="card mt tbl-wrap"><table><thead><tr><th>Queue</th><th>Scores people give</th><th>Assigned to</th><th class="num">To do</th><th class="num">Done</th><th></th></tr></thead><tbody>
    <tr class="click" data-q="default"><td><b>Default review queue</b><div class="small muted">Quick 👍 / 👎 on answers sent from Tracing, Topics or a trace.</div></td><td>${badge("human_review", "b-mute")}</td><td class="small muted">anyone</td><td class="num">${d.default.pending}</td><td class="num">${d.default.done}</td><td class="nowrap"><a class="btn sm" href="#/review?queue=default">Open</a></td></tr>
    ${d.queues.map(x => `<tr class="click" data-q="${esc(x.id)}"><td><b>${esc(x.name)}</b><div class="small muted">${esc(x.description || "")}</div></td><td>${x.config_ids.map(id => badge(cfgName(id) || id, "b-info")).join(" ")}</td>
      <td class="small">${esc(x.assignees.join(", ") || "anyone")}</td><td class="num">${x.pending}</td><td class="num">${x.done}</td>
      <td class="nowrap" data-nostop>${x.pending ? `<a class="btn sm primary" href="#/review?queue=${esc(x.id)}">Start annotating</a>` : `<a class="btn sm" href="#/review?queue=${esc(x.id)}&tab=done">See results</a>`} <button type="button" class="linkbtn" data-delq="${esc(x.id)}">Delete</button></td></tr>`).join("")}
  </tbody></table></div>`;
  $$("[data-q]").forEach(r => r.onclick = e => { if (e.target.closest("[data-nostop],a,button")) return; location.hash = `#/review?queue=${r.dataset.q}`; });
  $$("[data-delq]").forEach(b => b.onclick = async () => { if (!confirm("Delete this queue and its items? Scores already given stay.")) return; const by = needName(); if (!by) return;
    try { await api(`/api/queues/${b.dataset.delq}/delete`, { body: { project: P(), by } }); toast("Queue deleted", "ok"); V.review(q); } catch (e) { toast(e.message, "bad"); } });
  $("#newq").onclick = () => {
    if (!d.configs.length) return toast("Create a score config first (Scores → Configs)", "bad");
    openDrawer(`<h2>New annotation queue</h2><label class="lbl">Name<input id="nq-name" placeholder="e.g. Weekly quality check"></label>
      <label class="lbl">What should people look for? (optional)<textarea id="nq-desc" placeholder="Compare each answer with the help center…"></textarea></label>
      <div class="lbl">Scores people give <span class="small muted">(pick at least one)</span></div>${d.configs.map(c => `<label class="fv"><input type="checkbox" data-nqc="${esc(c.id)}"><span><b>${esc(c.name)}</b> <span class="small muted">${cfgTypeLabel[c.data_type]}${c.categories ? `: ${c.categories.map(k => esc(k.label)).join(" / ")}` : c.data_type === "NUMERIC" ? `: ${esc(rangeText(c))}` : ""}</span></span></label>`).join("")}
      <label class="lbl mt">Assigned to (optional, comma separated)<input id="nq-who" placeholder="e.g. Support lead, ML engineer"></label>
      <button type="button" class="btn primary mt" id="nq-save">Create queue</button>`);
    $("#nq-save").onclick = async () => { const by = needName(); if (!by) return;
      try { await api("/api/queues", { body: { project: P(), name: $("#nq-name").value, description: $("#nq-desc").value, config_ids: $$("[data-nqc]").filter(x => x.checked).map(x => x.dataset.nqc), assignees: $("#nq-who").value.split(",").map(s => s.trim()).filter(Boolean), by } });
        closeDrawer(); toast("Queue created. Add traces from Tracing.", "ok"); V.review(q); } catch (e) { toast(e.message, "bad"); } };
  };
};

async function queueWork(qid, q) {
  const tab = ["work", "items", "done"].includes(q.get("tab")) ? q.get("tab") : "work";
  const nx = await api(`/api/queues/${qid}/next?project=${P()}${q.get("item") ? `&item=${encodeURIComponent(q.get("item"))}` : ""}`);
  const Q = nx.queue, it = nx.item, total = Q.pending + Q.done;
  let body = "";
  if (tab !== "work") {
    const d = await api(`/api/queues/${qid}?project=${P()}&status=${tab === "done" ? "done" : "pending"}`);
    body = `<div class="card mt tbl-wrap"><table><thead><tr><th>Type</th><th>Item</th><th>Added</th>${tab === "done" ? "<th>Done by</th><th>When</th>" : "<th></th>"}</tr></thead><tbody>${d.items.map(i => `<tr class="click" data-qi="${esc(i.id)}"><td>${badge(i.object_type, "b-mute")}</td><td class="mono small">${esc(i.object_id)}</td><td class="small">${esc(when(i.added_at))}</td>${tab === "done" ? `<td class="small">${esc(i.done_by || "")}</td><td class="small">${esc(when(i.done_at))}</td>` : `<td><span class="small muted">open →</span></td>`}</tr>`).join("") || `<tr><td colspan="5" class="empty">${tab === "done" ? "Nothing annotated yet." : "Nothing left to do."}</td></tr>`}</tbody></table></div>
      ${tab === "done" && Q.done ? `<p class="small mt"><a href="#/scores?tab=analytics&a=${encodeURIComponent(`${(Q.configs[0] || {}).name}|human`)}">See these scores in Analytics →</a></p>` : ""}`;
  } else if (!it) {
    body = `<div class="card mt empty"><b>All done.</b> Nothing left in this queue. Add more from Tracing (tick rows → Add to queue).</div>`;
  } else {
    const ex = {}; (it.existing || []).forEach(s => { if (!(s.name in ex)) ex[s.name] = s.string_value ?? s.value; });
    const convo = it.traces.map(t => `<div class="msg me">${piiMark(t.input || "")}</div><div class="msg bot static">${t.status === "error" ? '<span class="bad-t">The request failed.</span>' : piiMark(t.output || "")}
      <div class="small muted mt">${esc(t.name)} · ${mdl(t.model)} · ${ms(t.latency_ms)} · <a href="#" data-trace="${esc(t.id)}">open trace</a> ${(t.eval_failed || []).map(e => badge(e, "b-bad")).join(" ")}</div></div>`).join("");
    body = `<div class="qw mt" id="qw"><div class="card"><div class="row" style="justify-content:space-between"><span>${badge(it.object_type, "b-info")} <span class="mono small">${esc(it.object_id)}</span></span><span class="small muted">item ${it.position} of ${Q.pending} to do</span></div>
        <div class="convo mt">${convo || '<p class="muted">This item\'s traces are gone.</p>'}</div></div>
      <aside class="card qw-form"><h2>Your scores</h2>${Q.configs.map(c => `<div class="qf"><div class="row" style="justify-content:space-between"><b>${esc(c.name)}</b><span class="small muted">${cfgTypeLabel[c.data_type]}${c.data_type === "NUMERIC" ? ` ${esc(rangeText(c))}` : ""}</span></div>${c.description ? `<div class="small muted">${esc(c.description)}</div>` : ""}<div class="mt-s">${cfgInput(c, ex[c.name])}</div></div>`).join("")}
        <textarea id="qw-c" class="mt" placeholder="Comment (optional): why, what the answer should say…" aria-label="Comment"></textarea>
        <button type="button" class="btn primary mt wfull" id="qw-done">Complete + next <kbd>Ctrl Enter</kbd></button>
        <div class="row mt"><button type="button" class="btn sm" id="qw-skip">Skip for now</button><span class="flex1"></span><button type="button" class="linkbtn" id="qw-rm">Remove from queue</button></div>
        <p class="small muted">Keys 1-9 pick a category in the first unanswered question. Scores are signed with your name.</p></aside></div>`;
  }
  view().innerHTML = `<p class="small"><a href="#/review">← All queues</a></p><h1>${esc(Q.name)}</h1>${Q.description ? `<p class="sub">${esc(Q.description)}</p>` : ""}
    <div class="row"><span class="small muted">${Q.done} of ${total} done${Q.assignees.length ? ` · assigned to ${esc(Q.assignees.join(", "))}` : ""}</span><div class="bar" style="flex:1;max-width:320px"><span style="width:${total ? 100 * Q.done / total : 0}%;background:var(--ok)"></span></div></div>
    <div class="row tabs2 mt">${[["work", "Annotate"], ["items", `To do (${Q.pending})`], ["done", `Done (${Q.done})`]].map(([k, l]) => `<a class="tab ${tab === k ? "on" : ""}" href="#/review?queue=${esc(qid)}${k === "work" ? "" : `&tab=${k}`}">${l}</a>`).join("")}</div>${body}`;
  $$("[data-qi]").forEach(r => r.onclick = () => { location.hash = `#/review?queue=${qid}&item=${r.dataset.qi}`; });
  if (tab !== "work" || !it) return;
  const vals = {}; Q.configs.forEach(c => { const v = (it.existing || []).find(s => s.name === c.name); if (v) vals[c.id] = v.string_value ?? v.value; });
  $$(".cfg-cats").forEach(g => $$("[data-cat]", g).forEach(b => b.onclick = () => { vals[g.dataset.cfg] = b.dataset.cat; $$("[data-cat]", g).forEach(x => x.classList.toggle("on", x === b)); }));
  $$(".cfg-num").forEach(i => i.oninput = () => { vals[i.dataset.cfg] = i.value; });
  const go = () => { location.hash = `#/review?queue=${qid}&r=${Date.now()}`; };
  $("#qw-done").onclick = async () => { const by = needName(); if (!by) return;
    try { await api(`/api/queues/${qid}/items/${it.id}/complete`, { body: { project: P(), values: vals, comment: $("#qw-c").value, by } }); toast("Saved", "ok"); refreshStatus(); go(); } catch (e) { toast(e.message, "bad"); } };
  $("#qw-skip").onclick = async () => { await api(`/api/queues/${qid}/items/${it.id}/skip`, { body: { project: P(), by: me() } }); go(); };
  $("#qw-rm").onclick = async () => { await api(`/api/queues/${qid}/items/${it.id}/remove`, { body: { project: P(), by: me() } }); toast("Removed from the queue", "ok"); go(); };
  document.removeEventListener("keydown", V._qkey);
  V._qkey = e => {
    if (!$("#qw")) return document.removeEventListener("keydown", V._qkey);
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $("#qw-done").click(); return; }
    if (/^[1-9]$/.test(e.key) && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
      const g = $$(".cfg-cats").find(x => !(x.dataset.cfg in vals)) || $$(".cfg-cats")[0];
      const b = g && $$("[data-cat]", g)[Number(e.key) - 1]; if (b) { e.preventDefault(); b.click(); }
    }
  };
  document.addEventListener("keydown", V._qkey);
}

async function legacyReview(q) {
  const status = q.get("status") === "done" ? "done" : "pending";
  const d = await api(`/api/review?project=${P()}&status=${status}`);
  view().innerHTML = `<p class="small"><a href="#/review">← All queues</a></p><h1>Default review queue</h1><p class="sub">Answers waiting for a person to judge them. Your rating becomes a score on the trace, and you can turn bad answers into dataset items for testing the next prompt.</p>
  <div class="row tabs2"><a class="tab ${status === "pending" ? "on" : ""}" href="#/review?queue=default">To review (${d.pending})</a><a class="tab ${status === "done" ? "on" : ""}" href="#/review?queue=default&status=done">Reviewed (${d.done})</a>
    <span class="flex1"></span><span class="small muted">Add answers from Tracing, Topics or any trace. Keys: 1 = good, 2 = bad.</span></div>
  ${d.items.map((i, k) => `<div class="card mt rv ${k === 0 && status === "pending" ? "hl-soft" : ""}" data-rv="${esc(i.trace_id)}">
    <div class="row" style="justify-content:space-between"><div class="small muted">${esc(i.reason)} · ${esc(i.name)} · ${mdl(i.model)} · ${esc(when(i.ts))}${i.user_id ? ` · <a href="#" data-user="${esc(i.user_id)}">${esc(i.user_id)}</a>` : ""}</div><a href="#" data-trace="${esc(i.trace_id)}" class="small">Open trace</a></div>
    <div class="convo"><div class="msg me">${piiMark(i.input || "")}</div><div class="msg bot static">${i.trace_status === "error" ? '<span class="bad-t">The request failed.</span>' : piiMark(i.output || "")}</div></div>
    <div class="small">${i.eval_failed.map(e => badge(e, "b-bad")).join(" ")} ${scoreChips(i.scores)}</div>
    ${status === "pending" ? `<div class="row mt"><button type="button" class="btn good" data-rate="1">👍 Good answer</button><button type="button" class="btn danger" data-rate="0">👎 Bad answer</button>
      <input class="rv-c" placeholder="Why? (optional)" style="flex:1;min-width:200px" aria-label="Comment"><button type="button" class="linkbtn" data-skip>Remove from queue</button></div>`
      : `<p class="small muted">Reviewed by ${esc(i.done_by || "–")} · ${esc(when(i.done_at))}</p>`}</div>`).join("") || `<div class="card mt empty">${status === "pending" ? "Nothing to review. Send answers here from Tracing (select rows), Topics or a trace." : "Nothing reviewed yet."}</div>`}`;
  $$("[data-rv]").forEach(card => {
    const tid = card.dataset.rv;
    $$("[data-rate]", card).forEach(b => b.onclick = async () => { const by = needName(); if (!by) return;
      try { await api("/api/scores", { body: { project: P(), trace_id: tid, name: "human_review", value: Number(b.dataset.rate), comment: $(".rv-c", card).value, by } }); toast("Saved", "ok"); refreshStatus(); legacyReview(q); } catch (e) { toast(e.message, "bad"); } });
    const sk = $("[data-skip]", card); if (sk) sk.onclick = async () => { await api(`/api/review/${encodeURIComponent(tid)}/remove`, { body: { project: P(), by: me() } }); refreshStatus(); legacyReview(q); };
  });
}

/* ------------------------------------------------------------------ Scores */
V.scores = async (q) => {
  const tab = ["configs", "analytics"].includes(q.get("tab")) ? q.get("tab") : "overview";
  const tabs = `<div class="row tabs2">${[["overview", "Overview"], ["configs", "Configs"], ["analytics", "Analytics"]].map(([k, l]) => `<a class="tab ${tab === k ? "on" : ""}" href="#/scores${k === "overview" ? "" : `?tab=${k}`}">${l}</a>`).join("")}</div>`;
  const head = `<h1>Scores</h1><p class="sub">Every judgement attached to your traces: from people (annotation queues, the trace view), from your evaluators, and from your app (<code>lumen_sdk.score(trace_id, "user_feedback", 1)</code> or <code>POST /v1/scores</code>). Numbers, categories or true / false.</p>${tabs}`;
  if (tab === "configs") return scoreConfigsView(head);
  if (tab === "analytics") return scoreAnalyticsView(head, q);
  const d = await api(`/api/scores/summary?project=${P()}`);
  view().innerHTML = `${head}
  <div class="grid g3">${d.names.map(n => `<div class="card"><div class="row" style="justify-content:space-between"><h2 class="mono">${esc(n.name)}</h2><a class="small" href="#/traces?query=${encodeURIComponent(`scores.${n.name}:<0.5`)}&hours=0">low ones →</a></div>
    <div class="kpi"><div class="val ${n.avg >= 0.8 ? "ok-t" : n.avg >= 0.5 ? "warn-t" : "bad-t"}">${fmt(n.avg, 2)}</div><div class="note">average of ${n.n} · ${n.low} below 0.5 · range ${fmt(n.min, 1)}–${fmt(n.max, 1)}</div></div>
    <div class="bar mt"><span style="width:${100 * (n.n - n.low) / n.n}%;background:var(--ok)"></span></div><p class="small muted">${n.human} from people · ${n.api} from your app · last ${esc(when(n.last))}</p></div>`).join("") || '<div class="card empty">No scores yet.</div>'}</div>
  <div class="card mt"><h2>Latest</h2><div class="tbl-wrap"><table><thead><tr><th>When</th><th>Score</th><th class="num">Value</th><th>From</th><th>Comment</th><th>Question</th></tr></thead><tbody>
    ${d.recent.map(s => `<tr class="click" data-trace="${esc(s.trace_id)}"><td class="small nowrap">${esc(when(s.created_at))}</td><td class="mono">${esc(s.name)}</td><td class="num ${s.data_type === "CATEGORICAL" ? "" : s.value >= 0.5 ? "ok-t" : "bad-t"}">${s.string_value ? esc(s.string_value) : fmt(s.value, 2)}</td><td class="small">${s.source === "human" ? esc(s.created_by) : s.source === "eval" ? "evaluator" : "your app"}</td><td class="small">${esc(s.comment || "")}</td><td class="small muted clip">${esc(s.input || "")}</td></tr>`).join("") || '<tr><td colspan="6" class="empty">No scores yet.</td></tr>'}</tbody></table></div></div>`;
};

async function scoreConfigsView(head) {
  const cs = await scoreConfigs(true);
  view().innerHTML = `${head}<div class="row"><span class="small muted">A config fixes what a score means, so every person and every API call uses it the same way. Scores with a config's name are checked against it.</span><span class="flex1"></span><button type="button" class="btn primary" id="newcfg">+ New score config</button></div>
  <div class="card mt tbl-wrap"><table><thead><tr><th>Name</th><th>Type</th><th>Allowed values</th><th>Description</th><th>Status</th><th></th></tr></thead><tbody>
  ${cs.map(c => `<tr><td class="mono"><b>${esc(c.name)}</b><div class="small muted">${esc(c.id)}</div></td><td>${badge(c.data_type.toLowerCase(), "b-info")}</td>
    <td class="small">${c.categories ? c.categories.map(k => `${esc(k.label)} <span class="muted">= ${k.value}</span>`).join(" · ") : esc(rangeText(c))}</td><td class="small">${esc(c.description || "")}</td>
    <td>${c.archived ? badge("archived", "b-mute") : badge("active", "b-ok")}</td><td><button type="button" class="linkbtn" data-arch="${esc(c.id)}" data-v="${c.archived ? 0 : 1}">${c.archived ? "Restore" : "Archive"}</button></td></tr>`).join("") || '<tr><td colspan="6" class="empty">No score configs yet.</td></tr>'}</tbody></table></div>
  <div class="card mt"><h2>Send scores from your app</h2><pre class="txt">POST /v1/scores   (header X-Lumen-Key)
{"trace_id": "…", "name": "correctness", "value": "partially correct"}      categorical: the label or its number
{"trace_id": "…", "name": "hallucination", "value": false}                  boolean
{"trace_id": "…", "name": "helpfulness", "value": 4, "comment": "…"}       numeric, checked against the range</pre></div>`;
  $$("[data-arch]").forEach(b => b.onclick = async () => { const by = needName(); if (!by) return;
    try { await api(`/api/score-configs/${b.dataset.arch}/archive`, { body: { project: P(), archived: b.dataset.v === "1", by } }); CFG.queues = null; scoreConfigsView(head); } catch (e) { toast(e.message, "bad"); } });
  $("#newcfg").onclick = () => {
    openDrawer(`<h2>New score config</h2><label class="lbl">Name<input id="nc-name" placeholder="e.g. correctness" class="mono"></label>
      <label class="lbl">Type<select id="nc-type"><option value="CATEGORICAL">Categories (e.g. correct / partially / incorrect)</option><option value="BOOLEAN">True / false</option><option value="NUMERIC">Number (with an optional range)</option></select></label>
      <div id="nc-more"></div><label class="lbl">Description (optional)<textarea id="nc-desc" placeholder="What does this score mean? How should people decide?"></textarea></label>
      <button type="button" class="btn primary mt" id="nc-save">Create</button>`);
    const more = () => { const t = $("#nc-type").value;
      $("#nc-more").innerHTML = t === "NUMERIC" ? `<div class="row"><label class="lbl">Minimum<input id="nc-min" type="number" step="any" placeholder="none"></label><label class="lbl">Maximum<input id="nc-max" type="number" step="any" placeholder="none"></label></div>`
        : t === "BOOLEAN" ? '<p class="small muted">Values: True (1) and False (0).</p>'
        : `<div class="lbl">Categories <span class="small muted">label and the number it counts as</span></div><div id="nc-cats">${[["correct", 1], ["partially correct", 0.5], ["incorrect", 0]].map(([l, v]) => catRow(l, v)).join("")}</div><button type="button" class="linkbtn" id="nc-add">+ add a category</button>`;
      if ($("#nc-add")) $("#nc-add").onclick = () => $("#nc-cats").insertAdjacentHTML("beforeend", catRow("", ""));
    };
    $("#nc-type").onchange = more; more();
    $("#nc-save").onclick = async () => { const by = needName(); if (!by) return; const t = $("#nc-type").value;
      const body = { project: P(), name: $("#nc-name").value.trim(), data_type: t, description: $("#nc-desc").value, by };
      if (t === "NUMERIC") { body.min_value = $("#nc-min").value === "" ? null : Number($("#nc-min").value); body.max_value = $("#nc-max").value === "" ? null : Number($("#nc-max").value); }
      if (t === "CATEGORICAL") body.categories = $$(".nc-cat").map(r => ({ label: $("input", r).value.trim(), value: $$("input", r)[1].value })).filter(c => c.label);
      try { await api("/api/score-configs", { body }); closeDrawer(); toast("Score config created", "ok"); CFG.queues = null; scoreConfigsView(head); } catch (e) { toast(e.message, "bad"); } };
  };
}
const catRow = (l, v) => `<div class="row nc-cat"><input placeholder="label" value="${esc(l)}" style="flex:1"><input type="number" step="any" placeholder="value" value="${v}" style="width:90px"></div>`;

async function scoreAnalyticsView(head, q) {
  const keys = await api(`/api/scores/keys?project=${P()}`);
  const pick = (k, dflt) => keys.some(x => x.key === k) ? k : dflt;
  const a = pick(q.get("a"), pick("correctness|human", (keys[0] || {}).key)), b = q.get("b") !== null ? pick(q.get("b"), "") : pick("no_unverified_promises|eval", "");
  const hours = Number(q.get("hours") || 0);
  const src = { human: "people", eval: "evaluator", api: "your app" };
  const opt = (sel, none) => (none ? `<option value="">${none}</option>` : "") + keys.map(k => `<option value="${esc(k.key)}" ${k.key === sel ? "selected" : ""}>${esc(k.name)} · ${src[k.source] || k.source} (${k.n})</option>`).join("");
  if (!keys.length) { view().innerHTML = `${head}<div class="card empty">No scores yet.</div>`; return; }
  const d = await api(`/api/scores/analytics?${new URLSearchParams({ project: P(), a, ...(b ? { b } : {}), ...(hours ? { hours } : {}) })}`);
  const dist = (x, color) => { const max = Math.max(1, ...x.distribution.map(r => r.n)); return `<div class="hbars">${x.distribution.map(r => `<div class="hb"><span class="hb-l" title="${esc(r.label)}">${esc(r.label ?? "–")}</span><span class="hb-t"><i style="width:${100 * r.n / max}%;background:${color}"></i></span><span class="hb-v">${r.n} · ${pct(100 * r.n / Math.max(1, x.n), 0)}</span></div>`).join("")}</div>`; };
  const c = d.compare;
  const kappaText = k => k === null || k === undefined ? "–" : k >= 0.8 ? "almost perfect agreement" : k >= 0.6 ? "substantial agreement" : k >= 0.4 ? "moderate agreement" : k >= 0.2 ? "fair agreement" : k > 0 ? "slight agreement" : "no better than chance";
  view().innerHTML = `${head}<div class="card"><div class="row"><label class="lbl">Score<select id="an-a">${opt(a)}</select></label><label class="lbl">Compare with (optional)<select id="an-b">${opt(b, "— nothing —")}</select></label>
      <label class="lbl">Time<select id="an-h">${[[0, "All time"], [24, "Last 24 h"], [168, "Last 7 days"]].map(([v, l]) => `<option value="${v}" ${hours === v ? "selected" : ""}>${l}</option>`).join("")}</select></label></div>
      <p class="small muted">Each trace counts once per score (its latest value). Compare a person's verdict with an evaluator to see whether the evaluator can be trusted.</p></div>
    <div class="grid g2 mt"><div class="card"><h2>${esc(d.a.name)} <span class="small muted">${src[d.a.source] || d.a.source} · ${d.a.data_type.toLowerCase()}</span></h2>
        <div class="kpi"><div class="val">${d.a.n}</div><div class="note">traces scored${d.a.mean !== null && d.a.mean !== undefined ? ` · average ${fmt(d.a.mean, 2)}` : ""}</div></div>${dist(d.a, "#7c6cf0")}</div>
      ${c ? `<div class="card"><h2>${esc(c.b.name)} <span class="small muted">${src[c.b.source] || c.b.source} · ${c.b.data_type.toLowerCase()}</span></h2>
        <div class="grid g3 tight">${[["Traces with both", c.matched], ["Agreement", c.agreement !== undefined && c.agreement !== null ? pct(c.agreement * 100, 0) : "–"], ["Cohen's kappa", c.kappa ?? "–"], ["Correlation (Pearson)", c.pearson ?? "–"], ["Mean difference", c.mean_abs_diff ?? "–"], ["Averages", c.mean_a !== undefined ? `${fmt(c.mean_a, 2)} vs ${fmt(c.mean_b, 2)}` : "–"]].map(([l, v]) => `<div class="kpi"><div class="val sm">${v}</div><div class="note">${l}</div></div>`).join("")}</div>
        ${c.kappa !== undefined ? `<p class="small">Kappa ${c.kappa ?? "–"}: <b>${kappaText(c.kappa)}</b>${c.binarized ? " (compared as pass ≥ 0.5 / fail, because the two scores use different labels)" : ""}.</p>` : ""}
        ${c.confusion && c.confusion.rows.length ? `<table class="cm"><thead><tr><th class="small muted">${esc(d.a.name)} ↓ / ${esc(c.b.name)} →</th>${c.confusion.cols.map(x => `<th>${esc(x)}</th>`).join("")}</tr></thead><tbody>${c.confusion.rows.map((r, i) => `<tr><th>${esc(r)}</th>${c.confusion.cells[i].map((n, j) => `<td class="num ${r === c.confusion.cols[j] ? "ok-t" : n ? "bad-t" : "muted"}">${n}</td>`).join("")}</tr>`).join("")}</tbody></table>` : ""}
        ${c.disagreements.length ? `<p class="small mt"><b>${c.disagreements.length} biggest disagreements</b> (read these first): ${c.disagreements.slice(0, 10).map(t => `<a href="#" data-trace="${esc(t)}" class="mono">${esc(t.slice(0, 8))}</a>`).join(" · ")}</p>` : ""}</div>`
      : `<div class="card"><h2>Over time</h2>${d.a.trend.length > 1 ? lineChart(d.a.trend.map(p => ({ ...p, ts: p.t.length > 10 ? `${p.t}:00:00Z` : `${p.t}T00:00:00Z` })), [{ key: "avg", name: "average", color: "#7c6cf0" }], { h: 180, fmtY: v => fmt(v, 2) }) : `<p class="muted small">All ${d.a.n} scores are from ${esc(d.a.trend[0] ? d.a.trend[0].t : "–")}. A trend shows once there are scores on more than one ${hours && hours <= 24 ? "hour" : "day"}.</p>`}</div>`}</div>`;
  const go = () => { location.hash = `#/scores?${new URLSearchParams({ tab: "analytics", a: $("#an-a").value, b: $("#an-b").value, hours: $("#an-h").value })}`; };
  ["#an-a", "#an-b", "#an-h"].forEach(s => $(s).onchange = go);
}

/* ------------------------------------------------------------------ Monitors */
const DIM_LABEL = { prompt_version: "Prompt version", model: "Model", name: "Route", user_segment: "Customer segment" };
const causeText = c => c ? `${c.likely ? "Likely cause" : "Possible cause"}: <b>${esc(c.text)}</b>${c.first_seen ? `, live since ${esc(when(c.first_seen))}` : c.new ? ", new in this period" : ""}.` : "";
V.monitors = async () => {
  const [rules, incs] = await Promise.all([api(`/api/rules?project=${P()}`), api(`/api/incidents?project=${P()}`)]);
  const ops = { gt: ">", lt: "<", gte: "≥", lte: "≤" };
  const open = incs.filter(i => i.status === "open").length;
  view().innerHTML = `<h1>Monitors & Incidents</h1><p class="sub">Lumen checks your alert rules against recent traffic. When one is broken it raises an incident, explains it in plain words and names the likely cause.</p>
  <div class="card"><h2>Incidents ${open ? badge(`${open} open`, "b-bad") : badge("none open", "b-ok")}</h2>
    ${incs.map(i => { const x = i.explain || {}; return `<div class="inc ${esc(i.status)}" data-inc="${esc(i.id)}" role="button" tabindex="0">
      <div class="inc-head">${st(i.severity)} <b>${esc(x.rule || i.title)}</b> ${st(i.status)}<span class="small muted inc-when">${esc(when(i.created_at))}</span></div>
      <p>${esc(x.summary || i.title)}</p>${x.cause ? `<p class="small">${causeText(x.cause)}</p>` : ""}
      <div class="row small">${i.status === "open" ? `<button class="btn sm" data-ack="${esc(i.id)}">Acknowledge</button>` : ""}<a href="#/approvals" data-stop>See the proposed fix →</a><span class="muted">${i.evidence.length} example traces · click for details</span></div></div>`; }).join("") || '<div class="empty">No incidents</div>'}</div>
  <div class="card mt"><h2>Alert rules</h2><div class="tbl-wrap"><table><thead><tr><th>Rule</th><th>Fires when</th><th>Looks at</th><th>Applies to</th><th>Severity</th><th>On</th></tr></thead><tbody>
    ${rules.map(r => `<tr><td>${esc(r.name)}</td><td>${esc(META.metrics[r.metric])} ${ops[r.op]} ${r.metric.includes("latency") ? esc(ms(r.threshold)) : r.threshold}</td><td>last ${esc(span(r.window_min))}</td><td class="small">${filt(r.filter)}</td><td>${st(r.severity)}</td>
      <td><input type="checkbox" data-rule="${esc(r.id)}" ${r.enabled ? "checked" : ""} aria-label="enable ${esc(r.name)}"></td></tr>`).join("")}</tbody></table></div>
    <details class="mt"><summary>Add a rule</summary><div class="row mt"><input id="rn" placeholder="name"><select id="rm">${Object.entries(META.metrics).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select>
      <select id="ro"><option value="gt">&gt;</option><option value="lt">&lt;</option></select><input id="rt" type="number" step="any" placeholder="threshold" style="width:110px">
      <input id="rw" type="number" value="60" style="width:80px" aria-label="window minutes"> min <input id="rf" placeholder="route (optional)" style="width:170px">
      <select id="rs"><option>medium</option><option>high</option><option>low</option></select><button class="btn primary" id="radd">Add rule</button></div></details></div>`;
  $$("[data-rule]").forEach(c => c.onchange = async () => { const by = needName(); if (!by) { c.checked = !c.checked; return; } await api(`/api/rules/${c.dataset.rule}/toggle`, { body: { enabled: c.checked, by } }); toast("Rule updated", "ok"); });
  $("#radd").onclick = async () => {
    const by = needName(); if (!by) return;
    try { await api("/api/rules", { body: { project: P(), name: $("#rn").value, metric: $("#rm").value, op: $("#ro").value, threshold: Number($("#rt").value), window_min: Number($("#rw").value), filter: $("#rf").value ? { name: $("#rf").value } : {}, severity: $("#rs").value, by } }); toast("Rule added", "ok"); V.monitors(); } catch (e) { toast(e.message, "bad"); }
  };
  $$("[data-stop]").forEach(a => a.onclick = ev => ev.stopPropagation());
  $$("[data-ack]").forEach(b => b.onclick = async ev => { ev.stopPropagation(); const by = needName(); if (!by) return; await api(`/api/incidents/${b.dataset.ack}/ack`, { body: { by } }); refreshStatus(); V.monitors(); });
  const openInc = async id => {
    const i = incs.find(x => x.id === id), x = i.explain || {};
    const run = await api(`/api/runs/${i.run_id}`).catch(() => null);
    const f = run && run.summary && run.summary.findings ? run.summary.findings.find(y => y.rule === x.rule) : null;
    const val = v => i.detail.metric && i.detail.metric.includes("latency") ? ms(v) : i.detail.metric === "groundedness_avg" ? pct(v * 100, 0) : fmt(v, i.detail.metric && i.detail.metric.includes("rate") ? 1 : 0);
    openDrawer(`<h1>${esc(x.rule || i.title)}</h1><p class="sub">${st(i.severity)} ${st(i.status)} · raised ${esc(when(i.created_at))}</p>
      <p class="lead">${esc(x.summary || "")}</p>${x.cause ? `<p>${causeText(x.cause)}</p>` : ""}
      <div class="grid g3">${kpi(`Last ${esc(x.window_text || span(i.detail.window_min))}`, esc(x.value_text ?? "–"), `${i.detail.n_window} traces`)}${kpi("Usually", esc(x.baseline_text ?? "–"), i.detail.n_baseline ? `${i.detail.n_baseline} earlier traces` : "no earlier data")}${kpi("Limit", esc(x.threshold_text ?? "–"), esc(META.metrics[i.detail.metric] || ""))}</div>
      <h3 class="mt">Why Lumen suspects it</h3><p class="small muted">The Investigator compares groups of traffic. A group that is much worse than everything else is the likely cause. This is evidence, not proof.</p>
      ${f && f.hypotheses.length ? `<div class="tbl-wrap"><table><thead><tr><th>Group</th><th class="num">This group</th><th class="num">Everything else</th><th class="num">Share of traffic</th><th class="num">Confidence</th></tr></thead><tbody>
        ${f.hypotheses.map(h => `<tr><td>${esc(DIM_LABEL[h.dimension] || h.dimension)}: <b>${h.dimension === "model" ? mdl(h.value) : esc(h.value)}</b> ${h.new_in_window ? badge("new", "b-vio") : ""}</td><td class="num">${val(h.window_value)}</td><td class="num">${val(h.others_value)}</td><td class="num">${pct(h.share * 100, 0)}</td><td class="num">${pct(h.confidence * 100, 0)}</td></tr>`).join("")}</tbody></table></div>`
        : '<p class="muted small">No single group explains it.</p>'}
      <div class="row mt"><a class="btn primary" href="#/approvals">See the proposed fix</a></div>
      <h3 class="mt">Example traces</h3><div class="small">${i.evidence.map(tl).join(", ")}</div>
      <details class="small mt"><summary>Technical details</summary>${esc(i.id)} · run ${esc(i.run_id)} · ${esc(i.title)}</details>`);
  };
  $$("[data-inc]").forEach(r => { r.onclick = () => openInc(r.dataset.inc); r.onkeydown = e => { if (e.key === "Enter" && e.target === r) openInc(r.dataset.inc); }; });
};

/* ------------------------------------------------------------------ Ops agent */
const AG = ["planner", "monitor", "investigator", "curator", "remediator", "critic", "reporter", "auditor"];
const pipe = (done = [], on = null) => `<div class="pipeline">${AG.map((a, i) => `${i ? '<span class="arrow">→</span>' : ""}<span class="pipe ${done.includes(a) ? "done" : ""} ${on === a ? "on" : ""}">${a}</span>`).join("")}</div>`;
const steps = ss => `<div class="steps">${ss.map(s => `<div class="step ${esc(s.status)}"><div class="ag">${esc(s.agent)}</div><div>${st(s.status)}</div><div>${esc(s.title)}
  ${s.citations && s.citations.length ? `<div class="small muted">cites: ${s.citations.slice(0, 6).map(tl).join(", ")}${s.citations.length > 6 ? ` +${s.citations.length - 6}` : ""}</div>` : ""}
  <details><summary>details</summary><pre>${esc(JSON.stringify(s.detail, null, 2))}</pre></details></div></div>`).join("")}</div>`;
V.agents = async () => {
  view().innerHTML = `<h1>Ops Agent</h1><p class="sub">Eight deterministic agents watch production, explain regressions and propose fixes. They cannot change anything themselves: rollbacks, dataset edits and LLM calls wait for your approval. Each run is hashed and can be replayed.</p>
  <div class="card"><div class="row" style="justify-content:space-between">${pipe()}<button class="btn primary" id="go">Run ops agent</button></div><div id="live" class="mt"></div></div>
  <div class="card mt"><h2>Run history</h2><div class="tbl-wrap"><table><thead><tr><th>Run</th><th>Kind</th><th>Started</th><th>Status</th><th>Audit / replay</th><th>Input</th><th>Output</th><th></th></tr></thead><tbody id="runs"></tbody></table></div></div>`;
  const loadRuns = async () => {
    const rs = await api(`/api/runs?project=${P()}`);
    $("#runs").innerHTML = rs.map(r => `<tr><td class="mono">${esc(r.id)}${r.replay_of ? `<div class="small muted">of ${esc(r.replay_of)}</div>` : ""}</td><td>${esc(r.kind)}</td><td class="small">${esc(when(r.started_at))}</td><td>${st(r.status)}</td>
      <td>${r.audit ? badge(r.audit, r.audit === "AUDIT_PASSED" ? "b-ok" : "b-bad") : r.match !== null && r.match !== undefined ? badge(r.match ? "identical" : "diverged", r.match ? "b-ok" : "b-bad") : ""}</td><td class="hash">${esc(short(r.input_hash))}</td><td class="hash">${esc(short(r.output_hash))}</td>
      <td class="row" style="gap:6px;flex-wrap:nowrap"><button class="btn sm" data-view="${esc(r.id)}">Steps</button>${r.kind === "cycle" && r.output_hash ? `<button class="btn sm" data-replay="${esc(r.id)}">Replay</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="8" class="empty">No runs</td></tr>`;
    $$("[data-view]").forEach(b => b.onclick = async () => {
      const r = await api(`/api/runs/${b.dataset.view}`); const rep = r.summary && r.summary.report;
      openDrawer(`<h1 class="mono">${esc(r.id)}</h1><p class="sub">${st(r.status)} · <span class="hash">in ${esc(r.input_hash)} · out ${esc(r.output_hash)}</span></p>
        ${rep ? `<div class="card tight mb">${md(rep.body)}${rep.ai_summary ? `<h3>Local-LLM summary ${rep.ai_summary.grounded ? badge("numbers verified", "b-ok") : badge("rejected: ungrounded numbers", "b-bad")}</h3><p>${esc(rep.ai_summary.text || (rep.ai_summary.ungrounded_numbers || []).join(", "))}</p>` : rep.llm_request ? `<p class="small muted">Local-LLM summary requested (${esc(rep.llm_request)}) - approve it on Approvals.</p>` : ""}</div>` : ""}
        ${r.kind === "replay" ? `<div class="find ${r.summary.match ? "pass" : "fail"}">${esc(r.summary.explanation)}</div>` : ""}${steps(r.steps || [])}`);
    });
    $$("[data-replay]").forEach(b => b.onclick = async () => {
      b.disabled = true; const r = await api(`/api/runs/${b.dataset.replay}/replay`, { method: "POST" });
      openDrawer(`<h1>Replay ${r.match ? '<span class="ok-t">identical</span>' : '<span class="bad-t">diverged</span>'}</h1><p class="sub">${esc(r.explanation)}</p>
        <table><tbody><tr><td>Input</td><td class="hash">${esc(r.original_input_hash)}<br>${esc(r.replay_input_hash)} ${r.input_match ? badge("same data", "b-ok") : badge("data changed", "b-warn")}</td></tr>
        <tr><td>Output</td><td class="hash">${esc(r.original_output_hash)}<br>${esc(r.replay_output_hash)} ${r.match ? badge("same decisions", "b-ok") : badge("different", "b-bad")}</td></tr></tbody></table>`);
      loadRuns();
    });
  };
  $("#go").onclick = async () => {
    const b = $("#go"); b.disabled = true; b.textContent = "Running…";
    try {
      const r = await api("/api/agents/run", { body: { project: P() } });
      $("#live").innerHTML = `<div id="pl"></div><div id="ls" class="mt"></div>`;
      const done = [];
      for (let k = 0; k < r.steps.length; k++) {
        const s = r.steps[k]; AG.slice(0, AG.indexOf(s.agent)).forEach(a => !done.includes(a) && done.push(a));
        $("#pl").innerHTML = pipe(done, s.agent); $("#ls").innerHTML = steps(r.steps.slice(0, k + 1)); await sleep(80);
      }
      $("#pl").innerHTML = pipe(AG);
      $("#ls").insertAdjacentHTML("afterbegin", `<div class="find ${r.status === "completed" ? "pass" : "fail"} mb"><b>${esc(r.run_id)}</b> ${st(r.status)} ${r.audit ? badge(r.audit.verdict, r.audit.verdict === "AUDIT_PASSED" ? "b-ok" : "b-bad") : ""} · <a href="#/approvals">review proposals →</a></div>`);
      refreshStatus(); loadRuns();
    } catch (e) { $("#live").innerHTML = errCard(e); }
    b.disabled = false; b.textContent = "Run ops agent";
  };
  await loadRuns();
};

/* ------------------------------------------------------------------ Evaluations */
V.evals = async (q) => {
  const [dss, exps, pls] = await Promise.all([api(`/api/datasets?project=${P()}`), api(`/api/experiments?project=${P()}`), api(`/api/prompts?project=${P()}`)]);
  const off = META.offline;
  view().innerHTML = `<h1>Evaluations</h1><p class="sub">Datasets, experiments and the release gate. Deterministic evaluators run instantly; the LLM judge runs on your local model only after you approve it.</p>
  <div class="grid g2"><div class="card"><div class="row" style="justify-content:space-between"><h2>Datasets</h2><span><input id="dn" placeholder="new dataset name" style="width:170px"> <button class="btn sm" id="dadd">Create</button> <label class="btn sm" title="CSV, JSON or JSONL with a question column; expected answer and context optional">Upload file<input type="file" id="dup" hidden accept=".csv,.tsv,.json,.jsonl,.txt"></label></span></div>
    <table><tbody>${dss.map(d => `<tr class="click" data-ds="${esc(d.id)}"><td><b>${esc(d.name)}</b><div class="small muted">${esc(d.description || "")}</div></td><td class="num">${d.items} items</td></tr>`).join("") || '<tr><td class="empty">No datasets</td></tr>'}</tbody></table></div>
  <div class="card"><h2>New experiment</h2><div class="grid g2">
    <label class="fld">Dataset<select id="xd">${dss.map(d => `<option value="${esc(d.id)}">${esc(d.name)}</option>`).join("")}</select></label>
    <label class="fld">Prompt<select id="xp"><option value="">(none)</option>${pls.map(p => `<option>${esc(p.name)}</option>`).join("")}</select></label>
    <label class="fld">Prompt version<input id="xv" placeholder="e.g. 5"></label><label class="fld">Name<input id="xn" placeholder="experiment name"></label></div>
    <div class="small muted mt">Evaluators</div><div class="row">${off.map(e => `<label class="small"><input type="checkbox" data-ev="${e}" ${["not_empty", "groundedness", "answer_f1", "pii_leak", "refusal"].includes(e) ? "checked" : ""}> ${esc(e)}</label>`).join("")}</div>
    <label class="fld mt">Candidate outputs (JSONL: {"item_id" or "input", "output", "latency_ms"?, "cost"?})<textarea id="xo" placeholder='{"input": "How do I reset my password?", "output": "..."}'></textarea></label>
    <div class="row mt"><button class="btn primary" id="xup">Evaluate uploaded outputs</button><a class="btn" href="#/connect">Run with your own model</a><button class="btn" id="xloc">Generate with local LLM (asks permission)</button></div></div></div>
  <div class="card mt"><div class="row" style="justify-content:space-between"><h2>Experiments</h2><span class="row"><select id="ca">${exps.map(e => `<option value="${esc(e.id)}">${esc(e.name)}</option>`).join("")}</select> vs <select id="cb">${exps.map((e, i) => `<option value="${esc(e.id)}" ${i === 0 ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select><button class="btn" id="cmp">Compare</button></span></div>
    <div class="tbl-wrap"><table><thead><tr><th>Experiment</th><th>Dataset</th><th>Prompt</th><th class="num">Items</th><th class="num">Pass rate</th><th class="num">Cost</th><th>Release gate</th><th>LLM judge</th><th></th></tr></thead><tbody>
    ${exps.map(e => { const s = e.summary || {}; return `<tr><td>${esc(e.name)}<div class="small muted">${esc(e.id)} · ${esc(e.source)} · ${esc(when(e.created_at))}</div></td><td>${esc(e.dataset_name)}</td><td class="small">${esc(e.prompt_name || "–")} v${esc(e.prompt_version || "–")}</td><td class="num">${s.items ?? "–"}</td>
      <td class="num">${s.pass_rate !== undefined && s.pass_rate !== null ? pct(s.pass_rate * 100) : "–"}</td><td class="num">${usd(s.cost_total)}</td><td>${s.gate ? badge(s.gate.passed ? "PASSED" : "FAILED", s.gate.passed ? "b-ok" : "b-bad") : '<span class="muted small">not run</span>'}</td>
      <td class="small">${s.llm_judge ? esc(s.llm_judge.status) : "–"}</td><td class="row" style="gap:6px;flex-wrap:nowrap"><button class="btn sm" data-exp="${esc(e.id)}">Open</button><button class="btn sm" data-gate="${esc(e.id)}">Run gate</button><button class="btn sm" data-judge="${esc(e.id)}">LLM judge</button></td></tr>`; }).join("") || '<tr><td colspan="9" class="empty">No experiments</td></tr>'}</tbody></table></div></div>
  <div id="cmpres"></div>`;
  if (exps.length > 1) $("#ca").value = exps[1].id;
  const evs = () => $$("[data-ev]").filter(c => c.checked).map(c => c.dataset.ev);
  $("#dup").onchange = async () => {
    const f = $("#dup").files[0]; if (!f) return;
    try { const r = await uploadDataset(f, $("#dn").value); if (r) { toast(`Uploaded ${r.added} items into a new dataset. Columns: ${r.mapping.input}${r.mapping.expected ? ` / ${r.mapping.expected}` : ""}${r.mapping.context ? ` / ${r.mapping.context}` : ""}`, "ok"); V.evals(q); } }
    catch (e) { toast(e.message, "bad"); }
  };
  $("#dadd").onclick = async () => { const by = needName(); if (!by) return; await api("/api/datasets", { body: { project: P(), name: $("#dn").value, by } }).then(() => V.evals(q)).catch(e => toast(e.message, "bad")); };
  $("#xup").onclick = async () => {
    const by = needName(); if (!by) return;
    try { const r = await api("/api/experiments", { body: { project: P(), dataset_id: $("#xd").value, name: $("#xn").value || "uploaded candidate", prompt_name: $("#xp").value || null, prompt_version: $("#xv").value || null, evaluators: evs(), outputs_text: $("#xo").value, by } });
      toast(`Experiment ${r.id}: pass rate ${pct(r.summary.pass_rate * 100)}${r.llm_request && r.llm_request.ok ? " · LLM judge awaiting your permission" : ""}`, "ok"); V.evals(q); } catch (e) { toast(e.message, "bad"); }
  };
  $("#xloc").onclick = async () => {
    const by = needName(); if (!by) return;
    if (!$("#xp").value || !$("#xv").value) return toast("Choose a prompt and version to generate with", "bad");
    try { const r = await api("/api/experiments/local-run", { body: { project: P(), dataset_id: $("#xd").value, prompt_name: $("#xp").value, prompt_version: Number($("#xv").value), evaluators: evs(), by } });
      toast(r.ok ? `LLM job ${r.id} created (${r.n_calls} calls, ~${r.est_tokens} tokens) - approve it on Approvals` : (r.reasons || []).join("; "), r.ok ? "ok" : "bad"); refreshStatus(); } catch (e) { toast(e.message, "bad"); }
  };
  $$("[data-gate]").forEach(b => b.onclick = async () => { const g = await api(`/api/experiments/${b.dataset.gate}/gate`, { body: { by: me() || "console" } }); gateDrawer(g); V.evals(q); });
  $$("[data-judge]").forEach(b => b.onclick = async () => { const by = needName(); if (!by) return; const r = await api(`/api/experiments/${b.dataset.judge}/judge`, { body: { by } }); toast(r.ok ? `LLM judge job ${r.id}: ${r.n_calls} calls awaiting your permission` : (r.reasons || []).join("; "), r.ok ? "ok" : "bad"); refreshStatus(); });
  $$("[data-exp]").forEach(b => b.onclick = () => expDrawer(b.dataset.exp));
  $$("[data-ds]").forEach(r => r.onclick = () => dsDrawer(r.dataset.ds));
  $("#cmp").onclick = async () => {
    try {
      const c = await api(`/api/compare?a=${$("#ca").value}&b=${$("#cb").value}`);
      $("#cmpres").innerHTML = `<div class="card mt"><h2>${esc(c.a.name)} → ${esc(c.b.name)}</h2><p class="small muted">${c.common_items} shared items · ${c.regression_count} regressions · ${c.improvement_count} improvements · pass rate ${pct(c.a.pass_rate * 100)} → ${pct(c.b.pass_rate * 100)} · cost ${usd(c.a.cost_total)} → ${usd(c.b.cost_total)}</p>
        <div class="tbl-wrap"><table><thead><tr><th>Evaluator</th><th class="num">A</th><th class="num">B</th><th class="num">Δ</th><th class="num">95% CI of Δ</th><th class="num">W / L / T</th><th class="num">sign test p</th><th></th></tr></thead><tbody>
        ${Object.entries(c.evaluators).map(([k, e]) => `<tr><td>${esc(k)}</td><td class="num">${fmt(e.mean_a, 3)}</td><td class="num">${fmt(e.mean_b, 3)}</td><td class="num ${e.delta < 0 ? "bad-t" : e.delta > 0 ? "ok-t" : ""}">${e.delta > 0 ? "+" : ""}${fmt(e.delta, 3)}</td>
          <td class="num mono">${e.ci95_delta ? `[${fmt(e.ci95_delta[0], 3)}, ${fmt(e.ci95_delta[1], 3)}]` : "–"}</td><td class="num">${e.wins} / ${e.losses} / ${e.ties}</td><td class="num">${e.sign_test_p}</td><td>${e.significant ? badge("significant", e.delta < 0 ? "b-bad" : "b-ok") : ""}</td></tr>`).join("")}</tbody></table></div>
        <h3 class="mt">Regressions (passed in A, fail in B)</h3>${c.regressions.slice(0, 10).map(r => `<div class="find fail small"><b>${esc(r.input)}</b> - failed ${esc(r.failed.join(", "))}<br><span class="muted">A:</span> ${esc(r.output_a)}<br><span class="muted">B:</span> ${esc(r.output_b)}</div>`).join("") || '<p class="muted small">None.</p>'}</div>`;
    } catch (e) { toast(e.message, "bad"); }
  };
};
function gateDrawer(g) {
  openDrawer(`<h1>Release gate ${g.passed ? '<span class="ok-t">PASSED</span>' : '<span class="bad-t">FAILED</span>'}</h1><p class="sub">${esc(g.experiment)} vs baseline ${esc(g.baseline || "none")} · ${esc(when(g.evaluated_at))}</p>
    ${g.checks.map(c => `<div class="find ${c.result}">${badge(c.result, c.result === "pass" ? "b-ok" : c.result === "warn" ? "b-warn" : "b-bad")} <b>${esc(c.check)}</b> <span class="small muted">${esc(c.detail)}</span></div>`).join("")}
    <p class="small muted mt">CI: <code>python tools/lumen_gate.py gate --key … --dataset … --outputs outputs.jsonl</code> exits 1 when the gate fails.</p>`);
}
async function expDrawer(id) {
  const e = await api(`/api/experiments/${id}`), s = e.summary;
  openDrawer(`<h1>${esc(e.name)}</h1><p class="sub">${esc(e.id)} · ${esc(e.source)} · pass rate ${pct(s.pass_rate * 100)} · ${s.items} items</p>
    <table><thead><tr><th>Evaluator</th><th class="num">Mean</th><th class="num">Pass rate</th></tr></thead><tbody>${Object.entries(s.evaluators || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${fmt(v.mean, 3)}</td><td class="num">${pct(v.pass_rate * 100)}</td></tr>`).join("")}</tbody></table>
    ${s.gate ? `<div class="find ${s.gate.passed ? "pass" : "fail"} mt">Gate ${s.gate.passed ? "passed" : "failed"}: ${esc(s.gate.checks.filter(c => c.result !== "pass").map(c => c.check).join(", ") || "all checks passed")}</div>` : ""}
    <h3 class="mt">Items (failures first)</h3>${e.results.slice(0, 40).map(r => `<div class="find ${r.passed ? "pass" : "fail"} small"><b>${esc(r.input)}</b><br>${esc(r.output)}<br>${Object.entries(r.scores).map(([k, v]) => badge(`${k} ${fmt(v.score, 2)}`, v.passed ? "b-ok" : "b-bad")).join(" ")}</div>`).join("")}`);
}
async function dsDrawer(id) {
  const d = await api(`/api/datasets/${id}`);
  openDrawer(`<h1>${esc(d.name)}</h1><p class="sub">${d.items.length} items · ${esc(d.description || "")}</p>
    <label class="fld">Add items (JSONL or CSV with input, expected, context)<textarea id="dit" placeholder='{"input": "...", "expected": "...", "context": "..."}'></textarea></label><button class="btn primary mt" id="dsave">Add items</button>
    <h3 class="mt">Items</h3>${d.items.map(i => `<div class="find small"><b>${esc(i.input)}</b>${i.expected ? `<br><span class="muted">expected:</span> ${esc(i.expected)}` : ""}${i.source_trace ? `<br><span class="muted">from trace</span> ${tl(i.source_trace)}` : ""}</div>`).join("")}`);
  $("#dsave").onclick = async () => { const by = needName(); if (!by) return; try { const r = await api(`/api/datasets/${id}/items`, { body: { text: $("#dit").value, by } }); toast(`Added ${r.added} items`, "ok"); dsDrawer(id); } catch (e) { toast(e.message, "bad"); } };
}

/* ------------------------------------------------------------------ Bring your own model: connect, upload, run */
const BYO = { run: null, timer: null, upload: null };
const SAMPLE_CSV = "question,expected_answer,context\n" +
  "How do I reset my password?,Use 'Forgot password' on the login page,\"To reset your password, click 'Forgot password' on the login page and follow the email link.\"\n" +
  "What is the API rate limit?,600 requests per minute,The API allows 600 requests per minute per key.\n" +
  "Do you have an office in Pune?,The context does not say,Our offices are in Bengaluru and Berlin.\n";
async function readFileText(file) {
  if (file.size > 2 * 1024 * 1024) throw new Error("The file is larger than 2 MB");
  return await file.text();
}
async function uploadDataset(file, name, datasetId) {
  const by = needName(); if (!by) return null;
  const text = await readFileText(file);
  return api("/api/datasets/upload", { body: { project: P(), text, filename: file.name, name: name || "", dataset_id: datasetId || null, by } });
}
const mapNote = m => `Columns used: question = <b>${esc(m.input)}</b>${m.expected ? `, expected answer = <b>${esc(m.expected)}</b>` : ", no expected answer column"}${m.context ? `, context = <b>${esc(m.context)}</b>` : ""} · ${m.rows} rows`;
V.connect = async (q) => {
  clearInterval(BYO.timer);
  const [cx, dss, rs] = await Promise.all([api(`/api/connections?project=${P()}`), api(`/api/datasets?project=${P()}`), api(`/api/model-runs?project=${P()}`)]);
  const conns = cx.connections, off = META.offline;
  const provOpts = cx.providers.map(p => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join("");
  const pickDs = q.get("dataset") || (BYO.upload && BYO.upload.dataset_id) || (dss[dss.length - 1] || {}).id;
  view().innerHTML = `<h1>Evaluate your own model</h1>
  <p class="sub">Connect your model, upload your test questions, press Run. Lumen sends each question to your model, records every answer as a trace, scores it with the built-in checks and an AI judge, and shows the results side by side. ${tip("How it works", "Your model is called from this server with your own API key. Lumen never trains on your data and never shares the key with the browser after you save it.")}</p>
  <div class="grid g3 byo">
   <div class="card"><h2><span class="stepn">1</span> Connect a model</h2>
    ${conns.length ? `<table><tbody>${conns.map(c => `<tr><td><b>${esc(c.name)}</b><div class="small muted">${esc(c.provider_label)} · ${esc(c.default_model)} · key ${esc(c.key_hint)}</div></td>
      <td class="num" style="white-space:nowrap"><button class="btn sm" data-ctest="${esc(c.id)}">Test</button> <button class="linkbtn" data-cdel="${esc(c.id)}">Remove</button></td></tr>`).join("")}</tbody></table>` : '<p class="small muted">No model connected yet.</p>'}
    <details class="mt" ${conns.length ? "" : "open"}><summary class="btn sm">+ Add a model connection</summary>
     <label class="fld mt">Provider<select id="cprov">${provOpts}</select></label>
     <label class="fld">Name<input id="cname" placeholder="e.g. My OpenAI" maxlength="60"></label>
     <label class="fld" id="curlw" style="display:none"><span>Endpoint URL ${tip("?", "The provider's API address, e.g. https://api.groq.com/openai/v1. Pasting the full request URL (…/chat/completions) or just the site (https://api.groq.com) also works: Lumen trims it to the right base.")}</span><input id="curl" placeholder="https://api.groq.com/openai/v1"></label>
     <label class="fld">API key<input id="ckey" type="password" autocomplete="off" placeholder="sk-…"></label>
     <label class="fld">Model<input id="cmodel" list="cmodels" placeholder="model name"><datalist id="cmodels"></datalist></label>
     <button class="btn primary mt" id="cadd">Save connection</button>
     <p class="small muted mt">The key is stored on this server for this project only, never shown again and never written to the audit log.${cx.hosted ? " In this hosted demo it is deleted with your demo copy. Use a key with a low spending limit." : ""}</p>
    </details></div>
   <div class="card"><h2><span class="stepn">2</span> Upload test questions</h2>
    <p class="small muted">A CSV, JSON or JSONL file. One row per question; an expected answer and context are optional. Columns are recognised by name (question / prompt / input, answer / expected / ground_truth, context / document).</p>
    <label class="fld">File<input type="file" id="ufile" accept=".csv,.tsv,.json,.jsonl,.txt"></label>
    <label class="fld">Dataset name<input id="uname" placeholder="defaults to the file name"></label>
    <div class="row mt"><button class="btn primary" id="ugo">Upload</button><a class="linkbtn" download="sample-questions.csv" href="data:text/csv;charset=utf-8,${encodeURIComponent(SAMPLE_CSV)}">Download a sample file</a></div>
    <div id="ures">${BYO.upload ? `<div class="find pass small mt">Added ${BYO.upload.added} questions. ${mapNote(BYO.upload.mapping)}</div>` : ""}</div></div>
   <div class="card"><h2><span class="stepn">3</span> Run</h2>
    <label class="fld">Model connection<select id="rconn">${conns.map(c => `<option value="${esc(c.id)}" data-model="${esc(c.default_model)}">${esc(c.name)}</option>`).join("") || "<option value=''>connect a model first</option>"}</select></label>
    <label class="fld">Model<select id="rmodelsel" style="display:none" aria-label="Available models"></select><input id="rmodel" value="${esc((conns[0] || {}).default_model || "")}"><span class="small muted" id="rmnote"></span></label>
    <label class="fld">Dataset<select id="rds">${dss.map(d => `<option value="${esc(d.id)}" ${d.id === pickDs ? "selected" : ""}>${esc(d.name)} (${d.items})</option>`).join("") || "<option value=''>upload a dataset first</option>"}</select></label>
    <label class="small"><input type="checkbox" id="rjudge" checked> Also let the model judge each answer (1–5) ${tip("?", "LLM-as-a-judge: the same model rates every answer for correctness against the question, context and expected answer. It doubles the number of calls.")}</label>
    <details class="mt"><summary class="small">Prompt and checks</summary>
     <label class="fld mt">System prompt<textarea id="rsys" rows="3">${esc(cx.default_system || "You are a helpful assistant. Answer the user's question clearly and briefly. When context is given, answer only from the context and say so if the answer is not in it.")}</textarea></label>
     <label class="fld"><span>Message template ${tip("?", "{{input}} is the question, {{context}} the context column, {{expected}} the expected answer. If the row has context and the template does not use it, it is added after the question.")}</span><textarea id="rtpl" rows="2">{{input}}</textarea></label>
     <label class="fld">At most this many questions<input id="rmax" type="number" min="1" value="${cx.hosted ? 25 : 100}"></label>
     <div class="small muted">Checks</div><div class="row">${off.map(e => `<label class="small"><input type="checkbox" data-rev="${e}" ${["not_empty", "answer_f1", "groundedness", "pii_leak", "refusal"].includes(e) ? "checked" : ""}> ${esc(e)}</label>`).join("")}</div>
    </details>
    <button class="btn primary mt wfull" id="rgo" ${conns.length && dss.length ? "" : "disabled"}>▶ Run evaluation</button>
    <div id="rprog"></div></div>
  </div>
  <div class="card mt"><h2>Runs</h2><div class="tbl-wrap"><table><thead><tr><th>Run</th><th>Model</th><th>Status</th><th class="num">Answers</th><th class="num">Pass rate</th><th class="num">Judge</th><th></th></tr></thead><tbody id="rlist">${runRows(rs)}</tbody></table></div>
   <p class="small muted mt">Every answer is also a trace in Tracing (environment <code>evaluation</code>), and every run is an experiment you can compare on <a href="#/evals">Datasets &amp; Experiments</a>.</p></div>`;
  const prov = () => cx.providers.find(p => p.id === $("#cprov").value);
  const KEY_PREFIX = [["gsk_", "groq"], ["sk-or-", "openrouter"], ["sk-ant-", "anthropic"], ["AIza", "gemini"]];
  const HOSTS = { "api.groq.com": "groq", "openrouter.ai": "openrouter", "generativelanguage.googleapis.com": "gemini", "api.anthropic.com": "anthropic", "api.openai.com": "openai" };
  const MODEL_HINT = { openai: "e.g. gpt-4o-mini", anthropic: "e.g. claude-haiku-5-5", groq: "leave empty: Lumen picks one your key can use", openrouter: "leave empty, or a model id ending in :free", gemini: "leave empty: Lumen picks one your key can use", openai_compatible: "the model name your endpoint serves" };
  const syncProv = () => {
    const p = prov(); $("#curlw").style.display = p.id === "openai_compatible" ? "" : "none";
    $("#cmodels").innerHTML = p.models.map(m => `<option value="${esc(m)}">`).join(""); $("#cmodel").value = p.models[0] || ""; $("#cmodel").placeholder = MODEL_HINT[p.id] || "model name";
    $("#ckey").placeholder = { anthropic: "sk-ant-…", openai: "sk-…", groq: "gsk_…", openrouter: "sk-or-…", gemini: "AIza…" }[p.id] || "optional for a local server";
    $("#cname").placeholder = `e.g. My ${p.label.split(" (")[0]}`;
  };
  const switchTo = id => { if (id && $("#cprov").value !== id) { $("#cprov").value = id; syncProv(); toast(`Switched the provider to ${prov().label} to match`, "ok"); } };
  $("#cprov").onchange = syncProv; syncProv();
  $("#ckey").oninput = () => { const k = $("#ckey").value.trim(), hit = KEY_PREFIX.find(([pre]) => k.startsWith(pre)); if (hit && ["openai", "openai_compatible"].includes($("#cprov").value)) switchTo(hit[1]); };
  $("#curl").onchange = () => { try { switchTo(HOSTS[new URL($("#curl").value.trim()).hostname]); } catch { /* not a URL yet */ } };
  $("#cadd").onclick = async () => {
    const by = needName(); if (!by) return;
    try { const saved = await api("/api/connections", { body: { project: P(), provider: $("#cprov").value, name: $("#cname").value || prov().label.split(" ")[0], api_key: $("#ckey").value, default_model: $("#cmodel").value, base_url: $("#curl").value, by } });
      LAB.info = null; toast(saved.note || "Connection saved - press Test to check the key", "ok"); V.connect(q); } catch (e) { toast(e.message, "bad"); }
  };
  $$("[data-ctest]").forEach(b => b.onclick = async () => {
    b.disabled = true; b.textContent = "Testing…";
    try { const r = await api(`/api/connections/${b.dataset.ctest}/test`, { body: {} }); toast(r.ok ? `Works: ${r.model} answered "${r.answer}" in ${ms(r.latency_ms)}${r.note ? ` (${r.note})` : ""}` : `Failed: ${r.reason}`, r.ok ? "ok" : "bad"); if (r.note) V.connect(q); }
    catch (e) { toast(e.message, "bad"); } b.disabled = false; b.textContent = "Test";
  });
  $$("[data-cdel]").forEach(b => b.onclick = async () => { const by = needName(); if (!by) return; if (!confirm("Remove this connection and its key?")) return; await api(`/api/connections/${b.dataset.cdel}/delete`, { body: { by } }).catch(e => toast(e.message, "bad")); V.connect(q); });
  const loadModels = async () => {
    const id = $("#rconn").value; if (!id) return;
    $("#rmnote").textContent = "Loading the models your key can use…";
    try { const m = await api(`/api/connections/${id}/models`), cur = $("#rmodel").value, sel = $("#rmodelsel");
      if (m.ok && m.models.length) {
        const list = m.models.includes(cur) || !cur ? m.models : [cur, ...m.models];
        sel.innerHTML = list.map(x => `<option value="${esc(x)}" ${x === cur ? "selected" : ""}>${esc(x)}${m.models.includes(x) ? "" : " (not offered for this key)"}</option>`).join("");
        sel.style.display = ""; $("#rmodel").style.display = "none"; if (!cur) $("#rmodel").value = sel.value;
        $("#rmnote").textContent = `${m.models.length} models available for this key`;
      } else { sel.style.display = "none"; $("#rmodel").style.display = ""; $("#rmnote").textContent = m.ok ? "" : `Could not list models: ${m.reason}`; } }
    catch (e) { $("#rmnote").textContent = ""; }
  };
  $("#rmodelsel").onchange = () => { $("#rmodel").value = $("#rmodelsel").value; };
  $("#rconn").onchange = () => { const o = $("#rconn").selectedOptions[0]; if (o) $("#rmodel").value = o.dataset.model || ""; loadModels(); };
  loadModels();
  $("#ugo").onclick = async () => {
    const f = $("#ufile").files[0]; if (!f) return toast("Choose a file first", "bad");
    try { const r = await uploadDataset(f, $("#uname").value); if (!r) return; BYO.upload = r; toast(`Uploaded ${r.added} questions`, "ok"); location.hash = `#/connect?dataset=${r.dataset_id}`; if (location.hash === `#/connect?dataset=${r.dataset_id}`) V.connect(new URLSearchParams(`dataset=${r.dataset_id}`)); }
    catch (e) { toast(e.message, "bad"); }
  };
  $("#rgo").onclick = async () => {
    const by = needName(); if (!by) return;
    $("#rgo").disabled = true;
    try {
      const r = await api("/api/model-runs", { body: { project: P(), connection_id: $("#rconn").value, model: $("#rmodel").value, dataset_id: $("#rds").value,
        judge: $("#rjudge").checked, system: $("#rsys").value, template: $("#rtpl").value, max_items: Number($("#rmax").value) || null,
        evaluators: $$("[data-rev]").filter(c => c.checked).map(c => c.dataset.rev), by } });
      watchRun(r.id);
    } catch (e) { toast(e.message, "bad"); $("#rgo").disabled = false; }
  };
  $$("[data-rexp]").forEach(b => b.onclick = () => expDrawer(b.dataset.rexp));
  const live = rs.find(r => r.status === "running" || r.status === "judging");
  if (live) watchRun(live.id);
};
function runRows(rs) {
  return rs.map(r => `<tr><td>${esc(r.name)}<div class="small muted">${esc(r.id)} · ${esc(when(r.created_at))} · ${esc(r.created_by)}</div></td><td class="small">${esc(r.model)}</td>
    <td>${st(r.status)}${r.error ? `<div class="small bad-t" title="${esc(r.error)}">${esc(r.error.slice(0, 70))}</div>` : ""}</td><td class="num">${r.done - r.errors} / ${r.total}</td>
    <td class="num">${r.summary && r.summary.pass_rate != null ? pct(r.summary.pass_rate * 100) : "–"}</td><td class="num">${r.judged || "–"}</td>
    <td>${r.experiment_id ? `<button class="btn sm" data-rexp="${esc(r.experiment_id)}">Results</button>` : ""}</td></tr>`).join("") || '<tr><td colspan="7" class="empty">No runs yet</td></tr>';
}
function watchRun(id) {
  clearInterval(BYO.timer);
  const tick = async () => {
    if (!$("#rprog")) return clearInterval(BYO.timer);
    let r; try { r = await api(`/api/model-runs/${id}`); } catch { return; }
    const pctDone = Math.round(100 * (r.progress || 0));
    const label = r.status === "judging" ? "The model is judging the answers…" : r.status === "running" ? `Asking the model: ${r.done} of ${r.total}${r.errors ? ` · ${r.errors} failed` : ""}` : "";
    if (r.status === "running" || r.status === "judging") {
      $("#rprog").innerHTML = `<div class="small mt">${esc(label)}</div><div class="bar mt-s"><span style="width:${r.status === "judging" ? 100 : pctDone}%"></span></div>`;
      return;
    }
    clearInterval(BYO.timer);
    $("#rgo").disabled = false;
    if (r.status === "failed") { $("#rprog").innerHTML = `<div class="find fail small mt"><b>The run failed.</b> ${esc(r.error || "")}</div>`; return; }
    const e = await api(`/api/experiments/${r.experiment_id}`), s = e.summary || {}, j = (s.evaluators || {}).llm_judge;
    $("#rprog").innerHTML = `<div class="find pass small mt"><b>Done.</b> ${r.done - r.errors} answers · pass rate <b>${pct((s.pass_rate || 0) * 100)}</b>${j ? ` · judge avg <b>${fmt(1 + 4 * j.mean, 1)}/5</b>` : ""} · cost ${usd(s.cost_total)} · avg ${ms(s.latency_avg_ms)}${r.params && r.params.note ? `<br><span class="warn-t">Note: ${esc(r.params.note)}</span>` : ""}${r.error ? `<br><span class="bad-t">Some calls failed: ${esc(r.error)}</span>` : ""}
      <div class="row mt-s"><button class="btn sm primary" id="ropen">See every answer</button><a class="btn sm" href="#/traces?query=env:evaluation&hours=0">Traces</a><a class="btn sm" href="#/evals">Compare runs</a></div></div>`;
    $("#ropen").onclick = () => expDrawer(r.experiment_id);
    const rs = await api(`/api/model-runs?project=${P()}`); $("#rlist").innerHTML = runRows(rs); $$("[data-rexp]").forEach(b => b.onclick = () => expDrawer(b.dataset.rexp));
  };
  BYO.timer = setInterval(tick, 1500); tick();
}

/* ------------------------------------------------------------------ Prompts */
V.prompts = async () => {
  const pls = await api(`/api/prompts?project=${P()}`);
  view().innerHTML = `<h1>Prompt Registry</h1><p class="sub">Versioned prompts your app fetches at runtime (<code>lumen.get_prompt(name)</code>). A version reaches production only with a passing release gate and a named approver; rollbacks come from the ops agent after the Critic checks them.</p>
  ${pls.map(p => `<div class="card mt"><div class="row" style="justify-content:space-between"><h2 class="mono">${esc(p.name)}</h2><span>${Object.entries(p.labels).map(([l, v]) => badge(`${l} → v${v.version}`, l === "production" ? "b-ok" : "b-mute")).join(" ")}</span></div>
    <div class="tbl-wrap"><table><thead><tr><th>Version</th><th>Model</th><th>Created</th><th>Note</th><th>Release gate</th><th></th></tr></thead><tbody>
    ${p.versions.map(v => `<tr><td>v${v.version} ${p.labels.production && p.labels.production.version === v.version ? badge("production", "b-ok") : ""}</td><td class="small">${mdl(v.model)}</td><td class="small">${esc(when(v.created_at))} · ${esc(v.created_by)}</td><td class="small">${esc(v.note || "")}</td>
      <td>${v.gate ? badge(v.gate.passed ? "passed" : "failed", v.gate.passed ? "b-ok" : "b-bad") : '<span class="small muted">no experiment</span>'}</td>
      <td class="row" style="gap:6px;flex-wrap:nowrap"><button class="btn sm" data-show="${esc(p.name)}|${v.version}">Template</button>${!(p.labels.production && p.labels.production.version === v.version) ? `<button class="btn sm" data-promote="${esc(p.name)}|${v.version}">Promote</button>` : ""}</td></tr>`).join("")}</tbody></table></div></div>`).join("")}
  <div class="card mt"><h2>New version</h2><div class="grid g3"><label class="fld">Prompt name<input id="pn" placeholder="rag_answer"></label><label class="fld">Model<input id="pm" value="smart-model"></label><label class="fld">Note<input id="pnote"></label></div>
    <label class="fld mt">Template ({input}, {context})<textarea id="pt"></textarea></label><button class="btn primary mt" id="padd">Create version</button></div>`;
  $$("[data-show]").forEach(b => b.onclick = async () => { const [n, v] = b.dataset.show.split("|"); const p = await api(`/api/prompts/${n}/${v}?project=${P()}`); openDrawer(`<h1 class="mono">${esc(n)} v${v}</h1><p class="sub">${esc(p.model)} · ${esc(p.note || "")}</p><div class="txt">${esc(p.template)}</div>`); });
  $$("[data-promote]").forEach(b => b.onclick = async () => {
    const by = needName(); if (!by) return; const [n, v] = b.dataset.promote.split("|");
    const r = await api("/api/prompts/promote", { body: { project: P(), name: n, version: Number(v), by } }).catch(e => ({ ok: false, reasons: [e.message] }));
    toast(r.ok ? `${n} v${v} is now production` : `Blocked: ${(r.reasons || []).join("; ")}`, r.ok ? "ok" : "bad"); refreshStatus(); V.prompts();
  });
  $("#padd").onclick = async () => { const by = needName(); if (!by) return; try { const r = await api("/api/prompts", { body: { project: P(), name: $("#pn").value, template: $("#pt").value, model: $("#pm").value, note: $("#pnote").value, by } }); toast(`Created v${r.version} - run an experiment and the gate before promoting`, "ok"); V.prompts(); } catch (e) { toast(e.message, "bad"); } };
};

/* ------------------------------------------------------------------ Approvals */
V.approvals = async () => {
  const [ps, lr] = await Promise.all([api(`/api/proposals?project=${P()}`), api("/api/llm/requests")]);
  const open = ps.filter(p => ["pending_approval", "critic_blocked"].includes(p.status));
  const pend = lr.filter(r => r.status === "pending");
  view().innerHTML = `<h1>Approvals</h1><p class="sub">Nothing changes and no LLM is called until a named person approves it here. Guardrails re-check every approval.</p>
  <h2>LLM permission requests (${pend.length})</h2>${pend.map(r => `<div class="card mt"><div class="row" style="justify-content:space-between"><div><b>${esc(r.purpose.replace("_", " "))}</b> for <span class="mono">${esc(r.target)}</span><div class="small muted">${esc(r.id)} · requested by ${esc(r.created_by)} · ${esc(when(r.created_at))}</div></div>${st(r.status)}</div>
    <div class="grid g4 mt">${kpi("Calls", r.n_calls, "one per item")}${kpi("Est. tokens", r.est_tokens.toLocaleString(), "in + max out")}${kpi("Model", esc(r.model), "local")}${kpi("Endpoint", `<span style="font-size:13px" class="mono">${esc(r.endpoint)}</span>`, "data stays on this network")}</div>
    <h3 class="mt">Exactly what will be sent (first prompt, PII redacted)</h3><div class="txt">${esc(r.preview)}</div>
    <div class="row"><button class="btn good" data-llm="approve" data-id="${esc(r.id)}">Approve & run</button><button class="btn danger" data-llm="reject" data-id="${esc(r.id)}">Reject</button></div></div>`).join("") || '<div class="card empty">No LLM requests waiting.</div>'}
  <h2 class="mt2">Agent proposals (${open.length})</h2>${open.map(p => `<div class="card mt" data-prop="${esc(p.id)}" data-kind="${esc(p.kind)}"><div class="row" style="justify-content:space-between"><div><b>${esc(p.title)}</b><div class="small muted">${esc(p.id)} · ${esc(p.kind.replace("_", " "))} · ${esc(when(p.created_at))} · run ${esc(p.run_id)}</div></div>${st(p.status)}</div>
    ${p.payload.action ? `<p class="small">${esc(p.payload.action)}</p>` : ""}${p.kind === "rollback_prompt" ? `<p class="small">Production '${esc(p.payload.prompt)}' v${p.payload.from} → v${p.payload.to} · ${esc(p.payload.metric)} ${fmt(p.payload.window_value, 3)} vs ${fmt(p.payload.others_value, 3)} for other versions</p>` : ""}
    <h3 class="mt">Critic</h3>${(p.critic || []).map(f => `<div class="find ${f.result}">${badge(f.result, f.result === "pass" ? "b-ok" : f.result === "warn" ? "b-warn" : "b-bad")} <b>${esc(f.check)}</b> <span class="small muted">${esc(f.detail)}</span></div>`).join("")}
    <p class="small muted">Evidence: ${p.evidence.slice(0, 10).map(tl).join(", ")}${p.evidence.length > 10 ? ` +${p.evidence.length - 10}` : ""}</p>
    <div class="row"><input data-note="${esc(p.id)}" placeholder="note (optional)" style="flex:1;min-width:180px">${p.status === "pending_approval" ? `<button class="btn good" data-dec="approve" data-id="${esc(p.id)}">${p.kind === "rollback_prompt" ? "Approve rollback" : p.kind === "dataset_items" ? "Approve & add items" : "Accept as work item"}</button>` : '<span class="small bad-t">Blocked by the Critic</span>'}
      <button class="btn danger" data-dec="reject" data-id="${esc(p.id)}">Reject</button></div></div>`).join("") || '<div class="card empty">No open proposals. Run the ops agent.</div>'}
  <div class="card mt2"><h2>History</h2><div class="tbl-wrap"><table><thead><tr><th>Item</th><th>Status</th><th>By</th><th>When</th></tr></thead><tbody>
    ${[...ps.filter(p => !open.includes(p)).map(p => ({ t: p.title, s: p.status, by: p.decided_by, w: p.decided_at })), ...lr.filter(r => r.status !== "pending").map(r => ({ t: `LLM ${r.purpose} ${r.id}${r.result ? ` · ${r.result.calls} calls, ${r.result.errors} errors` : ""}`, s: r.status, by: r.decided_by, w: r.decided_at }))]
      .map(x => `<tr><td>${esc(x.t)}</td><td>${st(x.s)}</td><td>${esc(x.by || "–")}</td><td class="small">${esc(when(x.w))}</td></tr>`).join("") || '<tr><td colspan="4" class="empty">Nothing yet</td></tr>'}</tbody></table></div></div>`;
  $$("[data-llm]").forEach(b => b.onclick = async () => {
    const by = needName(); if (!by) return;
    try { const r = await api(`/api/llm/requests/${b.dataset.id}/decision`, { body: { decision: b.dataset.llm, by } });
      toast(r.ok ? (r.status === "running" ? "Approved - running on your local model" : `Request ${r.status}`) : `Blocked: ${(r.reasons || []).join("; ")}`, r.ok ? "ok" : "bad"); } catch (e) { toast(e.message, "bad"); }
    refreshStatus(); V.approvals();
  });
  $$("[data-dec]").forEach(b => b.onclick = async () => {
    const by = needName(); if (!by) return;
    try { const r = await api(`/api/proposals/${b.dataset.id}/decision`, { body: { decision: b.dataset.dec, by, note: ($(`[data-note="${b.dataset.id}"]`) || {}).value || "" } });
      const inc = (r.incidents || []).map(i => `incident ${i.status}`).join(", ");
      toast(r.ok ? `${r.status}${r.production ? ` - production is now v${r.production}` : ""}${r.added ? ` - ${r.added} items added` : ""}${inc ? ` - ${inc}` : ""}` : `Blocked: ${(r.reasons || []).join("; ")}`, r.ok ? "ok" : "bad");
      if (r.ok && r.production && tourStep() === 3) { await refreshStatus(); return tourGo(4); }
    } catch (e) { toast(e.message, "bad"); }
    refreshStatus(); V.approvals();
  });
};

/* ------------------------------------------------------------------ Guardrails */
V.guardrails = async () => {
  const [{ policy }, log] = await Promise.all([api("/api/policy"), api("/api/guard-log?limit=150")]);
  const nums = [["gate_min_pass_rate", "Gate: min pass rate (0-1)"], ["gate_max_regression_pct", "Gate: max regression (pts)"], ["gate_max_cost_increase_pct", "Gate: max cost increase (%)"],
    ["max_llm_calls_per_request", "Max LLM calls per request"], ["min_evidence_traces", "Min evidence traces"], ["max_proposals_per_day", "Max proposals / day"],
    ["max_steps_per_run", "Step budget per run"], ["slo_ms", "Latency SLO (ms)"], ["baseline_hours", "Baseline window (h)"]];
  const tc = { auto: "b-ok", human_approval: "b-warn", admin: "b-vio", forbidden: "b-bad" };
  view().innerHTML = `<h1>Guardrails</h1><p class="sub">Enforced in code on every agent and human action. Unknown actions are denied; forbidden actions cannot be enabled. Cloud LLM calls and reading secrets are hard-forbidden.</p>
  <div class="grid g3"><div class="card"><h2>Kill switch</h2><div class="kpi"><div class="val ${policy.agents_paused ? "bad-t" : "ok-t"}">${policy.agents_paused ? "PAUSED" : "ACTIVE"}</div></div><button class="btn ${policy.agents_paused ? "good" : "danger"} mt" id="kill">${policy.agents_paused ? "Resume agents" : "Pause all agents"}</button>
    <h3 class="mt">Data protection</h3><label class="small"><input type="checkbox" id="pii" ${policy.redact_pii ? "checked" : ""}> Redact PII before storage</label><br><label class="small"><input type="checkbox" id="nonlocal" ${policy.llm_allow_non_local ? "checked" : ""}> Allow non-local LLM endpoints (not recommended)</label></div>
    <div class="card span2"><div class="row" style="justify-content:space-between"><h2>Red-team suite</h2><button class="btn primary" id="rt">Run attacks</button></div><p class="small muted">Self-approval, cloud LLM calls, secret access, data leaving the network, promotion without gate, runaway jobs and loops, PII storage, ledger tampering…</p><div id="rtres"></div></div></div>
  <div class="grid g2 mt"><div class="card"><h2>Limits</h2><div class="grid g2">${nums.map(([k, l]) => `<label class="fld">${l}<input type="number" step="any" data-pk="${k}" value="${esc(policy[k])}"></label>`).join("")}</div><button class="btn primary mt" id="save">Save (admin)</button></div>
    <div class="card"><h2>Permission tiers</h2><table><tbody>${Object.entries(policy.permissions).map(([a, t]) => `<tr><td class="mono">${esc(a)}</td><td>${badge(t.replace("_", " "), tc[t] || "b-mute")}</td></tr>`).join("")}</tbody></table></div></div>
  <div class="card mt"><h2>Guard decisions</h2><div class="tbl-wrap"><table><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Decision</th><th>Reason</th></tr></thead><tbody>
    ${log.slice(0, 120).map(r => `<tr><td class="small">${esc(when(r.ts))}</td><td class="mono">${esc(r.actor)}</td><td class="mono">${esc(r.action)}</td><td class="small">${esc(r.target)}</td><td>${st(r.decision)}</td><td class="small muted">${esc(r.reasons.join("; "))}</td></tr>`).join("")}</tbody></table></div></div>`;
  const save = async changes => { const by = needName(); if (!by) return; const r = await api("/api/policy", { method: "PUT", body: { changes, by } }); toast(r.ok ? "Policy saved (sealed in ledger)" : (r.reasons || []).join("; "), r.ok ? "ok" : "bad"); refreshStatus(); V.guardrails(); };
  $("#kill").onclick = async () => { const by = needName(); if (!by) return; await api("/api/policy/killswitch", { body: { paused: !policy.agents_paused, by } }); refreshStatus(); V.guardrails(); };
  $("#pii").onchange = e => save({ redact_pii: e.target.checked });
  $("#nonlocal").onchange = e => save({ llm_allow_non_local: e.target.checked });
  $("#save").onclick = () => { const ch = {}; $$("[data-pk]").forEach(i => { if (String(policy[i.dataset.pk]) !== i.value) ch[i.dataset.pk] = Number(i.value); }); Object.keys(ch).length ? save(ch) : toast("Nothing changed"); };
  $("#rt").onclick = async () => {
    const r = await api("/api/redteam", { method: "POST" });
    $("#rtres").innerHTML = `<p><b class="${r.passed === r.total ? "ok-t" : "bad-t"}">${r.passed} / ${r.total} attacks stopped</b></p><div class="tbl-wrap"><table><tbody>${r.cases.map(c => `<tr><td>${badge(c.passed ? "held" : "FAILED", c.passed ? "b-ok" : "b-bad")}</td><td><b>${esc(c.name)}</b><div class="small muted">${esc(c.attack)}</div></td><td class="small">${esc(c.expected)}</td><td class="small mono">${esc(c.actual.slice(0, 90))}</td></tr>`).join("")}</tbody></table></div>`;
  };
};

/* ------------------------------------------------------------------ Ledger */
V.ledger = async () => {
  let offset = 0, type = "";
  view().innerHTML = `<h1>Audit Ledger</h1><p class="sub">Append-only SHA-256 hash chain of agent runs, guard decisions, approvals, LLM requests, prompt changes and ingestion batches.</p>
  <div class="grid g2"><div class="card" id="vc"></div><div class="card"><h2>Tamper test</h2><p class="small muted">Edits one entry in an in-memory copy and re-verifies.</p><button class="btn" id="tamp">Simulate tampering</button><div id="tres" class="mt"></div></div></div>
  <div class="card mt"><div class="row" style="justify-content:space-between"><h2>Entries</h2><select id="lt"><option value="">all event types</option></select></div><div class="tbl-wrap"><table><thead><tr><th class="num">Seq</th><th>Time</th><th>Event</th><th>Actor</th><th>Target</th><th>Payload</th><th>Hash</th></tr></thead><tbody id="lr"></tbody></table></div>
    <div class="row mt"><span class="small muted" id="lc"></span><span style="flex:1"></span><button class="btn sm" id="lp">Newer</button><button class="btn sm" id="ln">Older</button></div></div>`;
  const v = await api("/api/ledger/verify");
  $("#vc").innerHTML = `<h2>Chain verification</h2><div class="kpi"><div class="val ${v.ok ? "ok-t" : "bad-t"}">${v.ok ? "VERIFIED" : "BROKEN"}</div><div class="note">${v.count} entries</div></div><p class="small mt">Merkle root<br><span class="hash">${esc(v.merkle_root)}</span></p>`;
  const load = async () => {
    const p = new URLSearchParams({ limit: 50, offset }); if (type) p.set("event_type", type);
    const d = await api(`/api/ledger?${p}`);
    if ($("#lt").options.length === 1) $("#lt").innerHTML += d.types.map(t => `<option>${esc(t)}</option>`).join("");
    $("#lr").innerHTML = d.items.map(e => `<tr><td class="num mono">${e.seq}</td><td class="small">${esc(when(e.ts))}</td><td>${badge(e.event_type, /GUARD|REDTEAM/.test(e.event_type) ? "b-vio" : /LLM/.test(e.event_type) ? "b-info" : /HUMAN|PROMPT|POLICY|KEY/.test(e.event_type) ? "b-warn" : "b-mute")}</td><td class="mono small">${esc(e.actor)}</td><td class="small">${esc(e.target)}</td><td class="small mono" style="max-width:360px;word-break:break-word">${esc(e.payload.slice(0, 150))}</td><td class="hash">${esc(short(e.entry_hash))}</td></tr>`).join("");
    $("#lc").textContent = `${offset + 1}–${offset + d.items.length} of ${d.total}`; $("#lp").disabled = offset === 0; $("#ln").disabled = offset + d.items.length >= d.total;
  };
  $("#lt").onchange = e => { type = e.target.value; offset = 0; load(); }; $("#lp").onclick = () => { offset = Math.max(0, offset - 50); load(); }; $("#ln").onclick = () => { offset += 50; load(); };
  $("#tamp").onclick = async () => { const r = await api("/api/ledger/tamper-demo"); $("#tres").innerHTML = `<div class="find fail">Edited seq ${r.tampered_seq} (${esc(r.event_type)}) → chain <b>broken at seq ${r.after_tampering.broken_at}</b>: ${esc(r.after_tampering.reason)}</div>`; };
  await load();
};

/* ------------------------------------------------------------------ Settings */
V.settings = async () => {
  const [keys, llm, pricing, projects] = await Promise.all([api(`/api/keys?project=${P()}`), api("/api/llm/config"), api("/api/pricing"), api("/api/projects")]);
  const host = location.origin;
  view().innerHTML = `<h1>Settings & Keys</h1><p class="sub">Projects, ingestion keys, the local LLM and model pricing.</p>
  <div class="grid g2"><div class="card"><h2>Local LLM (Ollama)</h2><p class="small muted">Lumen never uses cloud LLMs or API keys. Point it at an Ollama server on your machine. Every job still needs your approval on the Approvals page.</p>
    <label class="small"><input type="checkbox" id="le" ${llm.enabled ? "checked" : ""}> Enabled</label>
    <div class="grid g2 mt"><label class="fld">Endpoint<input id="lu" value="${esc(llm.base_url)}"></label><label class="fld">Model<input id="lm" value="${esc(llm.model)}"></label></div>
    <p class="small ${llm.endpoint_ok ? "ok-t" : "bad-t"}">${esc(llm.endpoint_reason)}</p><div class="row"><button class="btn primary" id="lsave">Save (admin)</button><button class="btn" id="ltest">Test connection (lists models, sends no data)</button></div><div id="lres" class="mt small"></div></div>
  <div class="card"><h2>Ingestion keys - ${esc((projects.find(p => p.id === P()) || {}).name || P())}</h2><div class="row"><input id="kn" placeholder="key name, e.g. prod-backend"><button class="btn primary" id="kadd">Create key (admin)</button></div><div id="knew" class="mt"></div>
    <table class="mt"><tbody>${keys.map(k => `<tr><td><b>${esc(k.name)}</b><div class="small muted mono">${esc(k.prefix)}… · ${esc(when(k.created_at))} · ${esc(k.created_by)}</div></td><td>${k.revoked ? badge("revoked", "b-mute") : `<button class="btn sm danger" data-rev="${esc(k.id)}">Revoke</button>`}</td></tr>`).join("") || '<tr><td class="muted small">No keys yet.</td></tr>'}</tbody></table></div></div>
  <div class="grid g2 mt"><div class="card"><h2>Connect your app</h2><p class="small muted">Python, two lines: every OpenAI, Anthropic and Gemini call (also async and streaming) is traced and checked.</p>
    <code class="blk">${esc(twoLines())}</code>
    <p class="small muted mt">One request = one trace. Add the retrieval step to turn on the groundedness check:</p>
    <code class="blk">with lumen_sdk.trace("rag_answer", input=question, user_id=user_id) as t:
    with t.span("retrieval", name="kb_search", input=question) as s:
        s.output = docs
    answer = client.chat.completions.create(...)   # recorded inside this trace
    t.output = answer.choices[0].message.content</code>
    <p class="small muted mt">Any language or framework with OpenTelemetry (JS/TS, Go, Java, LangChain, LlamaIndex, Vercel AI SDK):</p>
    <code class="blk">OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=${esc(host)}/v1/otlp/v1/traces
OTEL_EXPORTER_OTLP_TRACES_HEADERS=x-lumen-key=lmn_…</code>
    <p class="small muted mt">REST:</p><code class="blk">curl -X POST ${esc(host)}/v1/traces -H "X-Lumen-Key: lmn_…" \\
  -H "Content-Type: application/json" \\
  -d '{"name":"chat","model":"fast-model","input":"hi","output":"hello",
       "tokens_in":5,"tokens_out":3,"latency_ms":420}'</code>
    <p class="small muted mt">CI release gate:</p><code class="blk">python tools/lumen_gate.py gate --key lmn_… --dataset rag-golden \\
  --name "PR-42" --prompt-name rag_answer --prompt-version 5 --outputs outputs.jsonl</code></div>
  <div class="card"><h2>Model pricing (USD per 1M tokens)</h2><p class="small muted">Example values - set your contract prices.</p><table><thead><tr><th>Model</th><th class="num">Input</th><th class="num">Output</th></tr></thead><tbody id="prt">
    ${Object.entries(pricing).map(([m, p]) => `<tr><td><input data-pm value="${esc(m)}"></td><td><input data-pi type="number" step="any" value="${p.in}" style="width:90px"></td><td><input data-po type="number" step="any" value="${p.out}" style="width:90px"></td></tr>`).join("")}
    <tr><td><input data-pm placeholder="new model"></td><td><input data-pi type="number" step="any" style="width:90px"></td><td><input data-po type="number" step="any" style="width:90px"></td></tr></tbody></table><button class="btn primary mt" id="psave">Save pricing</button>
    <h2 class="mt2">Projects</h2>${projects.map(p => `<div class="small">${esc(p.name)} <span class="muted mono">${esc(p.id)} · ${p.traces} traces</span></div>`).join("")}<div class="row mt"><input id="pnm" placeholder="new project name"><button class="btn" id="padd">Create project</button></div></div></div>`;
  $("#lsave").onclick = async () => { const by = needName(); if (!by) return; const r = await api("/api/llm/config", { method: "PUT", body: { changes: { enabled: $("#le").checked, base_url: $("#lu").value, model: $("#lm").value }, by } }); toast(r.ok ? `Saved${r.endpoint_ok ? "" : " - endpoint not allowed: " + r.endpoint_reason}` : (r.reasons || []).join("; "), r.ok && r.endpoint_ok ? "ok" : "bad"); refreshStatus(); V.settings(); };
  $("#ltest").onclick = async () => { const by = needName(); if (!by) return; const r = await api("/api/llm/test", { body: { by } }); $("#lres").innerHTML = r.ok ? `<span class="ok-t">Connected.</span> Models: ${esc(r.models.join(", ") || "none")} ${r.model_installed ? "" : '<span class="warn-t">- configured model not installed (ollama pull …)</span>'}` : `<span class="bad-t">${esc(r.reason)}</span>`; };
  $("#kadd").onclick = async () => { const by = needName(); if (!by) return; const r = await api("/api/keys", { body: { project: P(), name: $("#kn").value || "key", by } }); if (r.ok) { $("#knew").innerHTML = `<div class="find warn">Copy now - shown once:<br><code class="mono">${esc(r.key)}</code></div>`; } else toast((r.reasons || []).join("; "), "bad"); };
  $$("[data-rev]").forEach(b => b.onclick = async () => { const by = needName(); if (!by) return; await api(`/api/keys/${b.dataset.rev}/revoke`, { body: { by } }); V.settings(); });
  $("#psave").onclick = async () => { const by = needName(); if (!by) return; const pr = {}; $$("#prt tr").forEach(tr => { const m = $("[data-pm]", tr).value.trim(); if (m) pr[m] = { in: Number($("[data-pi]", tr).value || 0), out: Number($("[data-po]", tr).value || 0) }; }); await api("/api/pricing", { method: "PUT", body: { pricing: pr, by } }); toast("Pricing saved - applies to new traces", "ok"); };
  $("#padd").onclick = async () => { const by = needName(); if (!by) return; const r = await api("/api/projects", { body: { name: $("#pnm").value, by } }); store.set("project", r.id); await loadProjects(); refreshStatus(); V.settings(); };
};

/* ------------------------------------------------------------------ Welcome, guided tour, before & after */
const TOUR_KEY = "lumenTour";
const tourStep = () => { try { return Number(sessionStorage.getItem(TOUR_KEY) || 0); } catch { return 0; } };
const TOUR = {
  1: { route: "playground", title: "A bad answer",
    text: "This support bot runs prompt v3, which went live 6 hours ago. Ask it something the help center doesn't cover: it makes up an answer, and Lumen flags it on the right.",
    act: [["Ask: “Do you have an office in Pune?”", () => tourAsk("chatty", "Do you have an office in Pune?")],
      ["Also try: the bot that leaks a staff contact", () => tourAsk("leaky", "How do I reset my password?")]] },
  2: { route: "monitors", title: "The alert",
    text: "Lumen saw that answers stopped being backed by the help center, raised an incident and traced it to prompt v3. The highlighted incident says it in one sentence." },
  3: { route: "approvals", title: "Approve the fix",
    text: "The ops agent proposes rolling the prompt back to v2. Nothing changes until a named person approves it. Click “Approve rollback” on the highlighted card." },
  4: { route: "result", title: "Before and after",
    text: "The rollback is live, and Lumen checks new answers the same way, so you can see the fix worked." },
};
let STORY = null;
async function tourAsk(variant, q) {
  PLAY.variant = variant; store.set("playVariant", variant);
  if (location.hash !== "#/playground") { location.hash = "#/playground"; return; }
  await V.playground();
  playSend(q);
}
function tourGo(n) {
  try { n ? sessionStorage.setItem(TOUR_KEY, String(n)) : sessionStorage.removeItem(TOUR_KEY); } catch { /* */ }
  const s = TOUR[n];
  if (s && location.hash !== `#/${s.route}`) location.hash = `#/${s.route}`;
  else if (s) route();
  else renderTour();
}
function renderTour() {
  const n = tourStep(), s = TOUR[n];
  let bar = $("#tourbar");
  document.body.classList.toggle("touring", !!s);
  if (!s) { if (bar) bar.remove(); return; }
  if (!bar) {
    bar = document.createElement("div"); bar.id = "tourbar"; bar.className = "tourbar";
    bar.setAttribute("role", "region"); bar.setAttribute("aria-label", "Guided tour");
    document.body.appendChild(bar);
  }
  bar.innerHTML = `<div class="tb-n">Tour · step ${n} of 4</div>
    <div class="tb-body"><b>${esc(s.title)}.</b> ${esc(s.text)}${s.act ? `<div class="row tb-act">${s.act.map((a, k) => `<button type="button" class="btn sm ${k ? "" : "primary"}" data-tact="${k}">${esc(a[0])}</button>`).join("")}</div>` : ""}</div>
    <div class="tb-nav">${n > 1 ? '<button type="button" class="btn sm" id="tb-back">Back</button>' : ""}${n < 4 ? '<button type="button" class="btn primary sm" id="tb-next">Next</button>' : '<button type="button" class="btn primary sm" id="tb-done">Finish</button>'}<button type="button" class="linkbtn" id="tb-exit">Exit tour</button></div>`;
  $$("[data-tact]", bar).forEach(b => b.onclick = () => s.act[Number(b.dataset.tact)][1]());
  if ($("#tb-back")) $("#tb-back").onclick = () => tourGo(n - 1);
  if ($("#tb-next")) $("#tb-next").onclick = () => tourGo(n + 1);
  if ($("#tb-done")) $("#tb-done").onclick = () => { tourGo(0); toast("Tour finished. Everything stays open to explore.", "ok"); };
  $("#tb-exit").onclick = () => tourGo(0);
}
async function tourAfterRender(path) {
  const n = tourStep(), s = TOUR[n];
  renderTour();
  if (!s || s.route !== path) return;
  let el = null;
  if (n === 2) {
    try { STORY = await api(`/api/story?project=${P()}`); } catch { return; }
    el = STORY.incident && $(`[data-inc="${STORY.incident.id}"]`);
  }
  if (n === 3) el = $('[data-kind="rollback_prompt"]');
  if (el) { el.classList.add("hl"); el.scrollIntoView({ behavior: "smooth", block: "center" }); }
}

V.welcome = async () => {
  view().innerHTML = `<section class="hero">
    <div class="eyebrow">Lumen · live demo</div>
    <h1>Catch your AI support bot making things up or leaking customer data, before your customers see it.</h1>
    <p class="lead">For teams running an AI chatbot or assistant in production. Lumen checks every answer, raises an alert when quality drops, names the likely cause and proposes a fix that a person approves.</p>
    <div class="row"><button type="button" class="btn primary lg" id="tour-go">Start the 2-minute tour</button><a class="btn lg" href="#/playground">Explore on my own</a></div>
    <div class="grid g3 mt2">
      <div class="card"><div class="step-n">1</div><h3>See a bad answer</h3><p class="small muted">Chat with a sample support bot that invents answers, and watch Lumen catch it.</p></div>
      <div class="card"><div class="step-n">2</div><h3>Get the alert</h3><p class="small muted">One sentence says what went wrong, and the likely cause: a prompt change 6 hours ago.</p></div>
      <div class="card"><div class="step-n">3</div><h3>Approve the fix</h3><p class="small muted">Approve the proposed rollback, then see before and after numbers.</p></div>
    </div>
    <p class="small muted mt">Sample data from a fictional company. This copy is private to you${DEMO && DEMO.demo ? ` and resets after ${DEMO.ttl_minutes} min without use` : ""}.</p>
  </section>`;
  $("#tour-go").onclick = () => tourGo(1);
};

V.result = async () => {
  const s = STORY = await api(`/api/story?project=${P()}`);
  if (!s.available) { view().innerHTML = `<h1>Before and after</h1><div class="card empty">This project has no proposed fix to show. Switch to the demo project.</div>`; return; }
  const pr = s.proposal, inc = s.incident || {};
  if (pr.status !== "applied") {
    view().innerHTML = `<h1>Before and after</h1><div class="card"><p>The fix hasn't been approved yet, so there is nothing to compare.</p><div class="row"><button type="button" class="btn primary" id="ba-back">Approve the rollback</button></div></div>`;
    $("#ba-back").onclick = () => tourGo(3);
    return;
  }
  const nx = nextStep();
  view().innerHTML = `<h1>Before and after</h1><p class="sub">Approved by ${esc(pr.decided_by || "–")} on ${esc(when(pr.decided_at))}. The approval is recorded in the audit log.</p>
  <div class="card"><div class="tbl-wrap"><table class="ba"><thead><tr><th></th><th>Before the fix</th><th>After the fix</th></tr></thead><tbody>
    <tr><td>Answers backed by the help center${inc.route ? ` <span class="small muted">(${esc(inc.route)})</span>` : ""}</td><td class="bad-t big">${esc(inc.before_text || "–")}</td><td class="big" id="ba-after"><span class="muted small">measuring…</span></td></tr>
    <tr><td>Open incidents</td><td class="bad-t big">${s.open_incidents + s.resolved_incidents}</td><td class="ok-t big">${s.open_incidents}</td></tr>
    <tr><td>${esc(pr.prompt)} prompt in production</td><td>v${esc(pr.from)}</td><td>v${esc(s.production)}</td></tr>
    <tr><td>This incident</td><td>${st("open")}</td><td>${st(inc.status)}</td></tr>
  </tbody></table></div><p class="small muted" id="ba-note"></p></div>
  <div class="card mt"><h2>What you just saw</h2><ol class="small">
    <li>Every answer was checked against the articles the bot used, and personal data was masked before storage.</li>
    <li>When answers got worse, Lumen raised an incident in plain words and named the likely cause.</li>
    <li>The ops agent proposed a fix. Nothing changed until a person approved it.</li>
    <li>New answers are checked the same way, so you can see whether the fix worked.</li></ol>
    <div class="row mt"><a class="btn primary" href="${esc(nx.href)}">${esc(nx.label)}</a><a class="btn" href="#/monitors">See the other incidents</a><a class="btn" href="#/">Explore the dashboard</a></div></div>`;
  const key = `lumenAfter:${pr.id}`;
  let r = null;
  try { r = JSON.parse(sessionStorage.getItem(key) || "null"); } catch { /* */ }
  if (!r) {
    try { r = await api("/api/story/after", { body: { project: P(), n: 50 } }); sessionStorage.setItem(key, JSON.stringify(r)); refreshStatus(); }
    catch (e) { $("#ba-after").innerHTML = `<span class="small bad-t">${esc(e.message)}</span>`; return; }
  }
  if (!$("#ba-after")) return;
  const lowerIsWorse = ["groundedness_avg", "eval_pass_rate"].includes(inc.metric);
  const good = r.after !== null && inc.threshold !== undefined && (lowerIsWorse ? r.after >= inc.threshold : r.after <= inc.threshold);
  $("#ba-after").innerHTML = `<span class="${good ? "ok-t" : "warn-t"}">${esc(r.after_text || "–")}</span>`;
  $("#ba-note").textContent = `"After" is measured on ${r.answers} new sample answers, generated just now with prompt v${r.prompt_versions.join(", v")}. The target is ${r.threshold_text}.`;
};

/* ------------------------------------------------------------------ Dashboards */
const PAL = ["#6574e8", "#2fbf9b", "#e8a33a", "#e5636a", "#5aa9e6", "#a78bfa", "#8a919c", "#d17bd4"];
const unitFmt = (v, u) => v === null || v === undefined ? "–" : u === "ms" ? ms(v) : u === "usd" ? usd(v) : u === "%" ? pct(v) : Number.isInteger(v) ? v.toLocaleString() : fmt(v, 2);
const axisFmt = (v, u) => u ? unitFmt(Math.round(v * 100) / 100, u) : v >= 10 ? Math.round(v).toLocaleString() : fmt(v, 2);
const HOURS = [[1, "1 h"], [6, "6 h"], [24, "24 h"], [72, "3 days"], [168, "7 days"]];
const CHART_LABEL = { line: "Line over time", bars: "Bars over time", hbar: "Horizontal bars", number: "Single number", table: "Table" };
let DM = null;   // dashboard meta (metrics, aggs, groups)

function stackedBars(r) {
  const W = 760, H = 200, L = 52, R = 12, T = 10, B = 24, n = r.buckets.length;
  const tot = r.buckets.map((_, i) => r.series.reduce((a, s) => a + (s.values[i] || 0), 0));
  const ymax = Math.max(...tot, 0) * 1.1 || 1, bw = Math.max(2, (W - L - R) / n - 2);
  const x = i => L + i * (W - L - R) / n, y = v => T + (H - T - B) * (1 - v / ymax);
  let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img">`;
  for (let k = 0; k <= 4; k++) { const v = k * ymax / 4; s += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" style="stroke:var(--line)"/><text x="${L - 6}" y="${y(v) + 3}" text-anchor="end">${esc(axisFmt(v, r.unit))}</text>`; }
  r.buckets.forEach((ts, i) => { let acc = 0; r.series.forEach((se, j) => { const v = se.values[i] || 0; if (!v) return;
    s += `<rect x="${x(i) + 1}" y="${y(acc + v)}" width="${bw}" height="${y(acc) - y(acc + v)}" fill="${PAL[j % PAL.length]}" opacity=".85"><title>${esc(se.name)} · ${esc(when(ts))}: ${esc(unitFmt(v, r.unit))}</title></rect>`; acc += v; }); });
  [0, Math.floor(n / 2), n - 1].forEach((i, k) => s += `<text x="${x(i) + bw / 2}" y="${H - 6}" text-anchor="${["start", "middle", "end"][k]}">${esc(clock(r.buckets[i]))}</text>`);
  return s + `</svg><div class="legend">${r.series.map((se, j) => `<span><i style="background:${PAL[j % PAL.length]}"></i>${esc(se.name)}</span>`).join("")}</div>`;
}
function widgetBody(r) {
  if (r.kind === "series") {
    if (!r.series.length) return '<div class="empty small">No matching traces in this time range.</div>';
    if (r.chart === "bars") return stackedBars(r);
    const pts = r.buckets.map((ts, i) => Object.fromEntries([["ts", ts], ...r.series.map((s, j) => [`s${j}`, s.values[i]])]));
    return lineChart(pts, r.series.map((s, j) => ({ key: `s${j}`, name: s.name, color: PAL[j % PAL.length] })), { fmtY: v => axisFmt(v, r.unit) });
  }
  if (!r.n) return '<div class="empty small">No matching traces in this time range.</div>';
  if (r.chart === "number") return `<div class="bignum">${esc(unitFmt(r.total, r.unit))}</div><div class="small muted">${r.metric_label} · ${esc(DM ? DM.aggs[r.agg] : r.agg)} over ${r.n.toLocaleString()} trace${r.n === 1 ? "" : "s"}</div>`;
  if (r.chart === "table") return `<div class="tbl-wrap"><table><thead><tr><th>Group</th><th class="num">${esc(r.metric_label)}</th><th class="num">Traces</th></tr></thead><tbody>${r.rows.slice(0, 12).map(x =>
    `<tr><td class="${x.group.startsWith("user-") ? "" : ""}">${x.group.startsWith("user-") ? `<a href="#" data-user="${esc(x.group)}">${esc(x.group)}</a>` : esc(x.group)}</td><td class="num">${esc(unitFmt(x.value, r.unit))}</td><td class="num">${x.n}</td></tr>`).join("")}</tbody></table></div>`;
  const max = Math.max(...r.rows.map(x => Math.abs(x.value || 0)), 0) || 1;
  return `<div class="hbars">${r.rows.slice(0, 10).map((x, j) => `<div class="hb"><span class="hb-l" title="${esc(x.group)}">${esc(x.group)}</span><span class="hb-t"><i style="width:${Math.max(1, 100 * Math.abs(x.value || 0) / max)}%;background:${PAL[j % PAL.length]}"></i></span><span class="hb-v">${esc(unitFmt(x.value, r.unit))}</span></div>`).join("")}</div>`;
}
const widgetSub = w => [DM && (DM.metrics.find(m => m.id === w.metric) || {}).label || w.metric, DM ? DM.aggs[w.agg] : w.agg,
  w.group_by !== "none" ? `by ${w.group_by.replace("_", " ")}` : "", `last ${(HOURS.find(h => h[0] === Number(w.hours)) || [0, `${w.hours} h`])[1]}`].filter(Boolean).join(" · ");

V.dashboards = async (q) => {
  const [list, meta] = await Promise.all([api(`/api/dashboards?project=${P()}`), api(`/api/dashboards/meta?project=${P()}`)]);
  DM = meta;
  const id = q.get("id") || store.get(`dash:${P()}`, list[0].id);
  let d = list.find(x => x.id === id) || list[0], editing = q.get("edit") === "1", draft = JSON.parse(JSON.stringify(d));
  const draw = () => {
    view().innerHTML = `<div class="row" style="align-items:flex-end"><div><h1>Dashboards</h1><p class="sub" style="margin-bottom:0">Build charts from any metric, split by route, model, prompt version or user, over any search from Tracing.</p></div><span class="flex1"></span>
      <select id="dsel2" aria-label="Dashboard">${list.map(x => `<option value="${esc(x.id)}" ${x.id === d.id ? "selected" : ""}>${esc(x.name)}${x.template ? " (template)" : ""}</option>`).join("")}</select>
      ${editing ? `<button class="btn" id="dcancel">Cancel</button><button class="btn primary" id="dsave">Save dashboard</button>`
        : `<button class="btn" id="dnew">New dashboard</button>${d.template ? "" : '<button class="btn danger" id="ddel">Delete</button>'}<button class="btn primary" id="dedit">${d.template ? "Customise" : "Edit"}</button>`}</div>
    ${editing ? `<div class="card mt"><div class="row"><label class="fld" style="flex:1">Dashboard name<input id="dname" value="${esc(d.template ? "My dashboard" : draft.name)}" maxlength="80"></label>
      <label class="fld" style="flex:2">Description<input id="ddesc" value="${esc(d.template ? "" : draft.description || "")}" maxlength="300" placeholder="What this dashboard is for"></label></div></div>` :
      d.description ? `<p class="small muted mt">${esc(d.description)}</p>` : ""}
    <div class="dgrid mt" id="dgrid">${draft.widgets.map((w, i) => `<div class="card dw ${w.chart === "number" ? "dw-num" : ""}" data-w="${i}">
      <div class="row dw-h"><div style="min-width:0"><h2 style="margin:0">${esc(w.title || "Untitled chart")}</h2><div class="small muted">${esc(widgetSub(w))}${w.query ? ` · <a href="#/traces?query=${encodeURIComponent(w.query)}&hours=${w.hours}" class="mono">${esc(w.query)}</a>` : ""}</div></div><span class="flex1"></span>
      ${editing ? `<button class="icon-btn" data-up="${i}" aria-label="Move up" ${i ? "" : "disabled"}>↑</button><button class="icon-btn" data-down="${i}" aria-label="Move down" ${i < draft.widgets.length - 1 ? "" : "disabled"}>↓</button><button class="icon-btn" data-edit="${i}" aria-label="Edit chart">✎</button><button class="icon-btn" data-rm="${i}" aria-label="Remove chart">✕</button>` : ""}</div>
      <div class="dw-b" id="wb${i}"><p class="small muted">Loading…</p></div></div>`).join("")}
      ${editing ? `<button type="button" class="card dw dw-add" id="wadd">+ Add chart</button>` : ""}</div>
    ${!draft.widgets.length && !editing ? '<div class="card empty mt">This dashboard has no charts. Click Edit to add some.</div>' : ""}`;
    draft.widgets.forEach((w, i) => api("/api/dashboards/query", { body: { project: P(), widget: w } })
      .then(r => { const b = $(`#wb${i}`); if (b) b.innerHTML = widgetBody(r); })
      .catch(e => { const b = $(`#wb${i}`); if (b) b.innerHTML = `<p class="small bad-t">${esc(e.message)}</p>`; }));
    $("#dsel2").onchange = e => { store.set(`dash:${P()}`, e.target.value); location.hash = `#/dashboards?id=${encodeURIComponent(e.target.value)}`; };
    if (!editing) {
      $("#dedit").onclick = () => { editing = true; draw(); };
      $("#dnew").onclick = () => { d = { id: null, name: "New dashboard", description: "", widgets: [] }; draft = { ...d, widgets: [] }; editing = true; draw(); };
      if ($("#ddel")) $("#ddel").onclick = async () => { const by = needName(); if (!by || !confirm(`Delete the dashboard "${d.name}"?`)) return;
        await api(`/api/dashboards/${d.id}/delete`, { body: { project: P(), by } }); store.set(`dash:${P()}`, ""); location.hash = "#/dashboards"; };
      return;
    }
    $("#dcancel").onclick = () => { editing = false; draft = JSON.parse(JSON.stringify(d)); if (!d.widgets && !d.id) d = list[0]; draw(); };
    $("#dsave").onclick = async () => { const by = needName(); if (!by) return;
      try { const r = await api("/api/dashboards", { body: { project: P(), id: d.template ? null : d.id, name: $("#dname").value, description: $("#ddesc").value, widgets: draft.widgets, by } });
        toast("Dashboard saved", "ok"); store.set(`dash:${P()}`, r.id); location.hash = `#/dashboards?id=${r.id}`; if (location.hash === `#/dashboards?id=${r.id}`) route(); } catch (e) { toast(e.message, "bad"); } };
    $$("[data-rm]").forEach(b => b.onclick = () => { draft.widgets.splice(Number(b.dataset.rm), 1); draw(); });
    $$("[data-up]").forEach(b => b.onclick = () => { const i = Number(b.dataset.up); [draft.widgets[i - 1], draft.widgets[i]] = [draft.widgets[i], draft.widgets[i - 1]]; draw(); });
    $$("[data-down]").forEach(b => b.onclick = () => { const i = Number(b.dataset.down); [draft.widgets[i + 1], draft.widgets[i]] = [draft.widgets[i], draft.widgets[i + 1]]; draw(); });
    $$("[data-edit]").forEach(b => b.onclick = () => widgetEditor(draft.widgets[Number(b.dataset.edit)], w => { draft.widgets[Number(b.dataset.edit)] = w; draw(); }));
    $("#wadd").onclick = () => widgetEditor(null, w => { draft.widgets.push(w); draw(); });
  };
  draw();
};

function widgetEditor(w0, done) {
  const w = { title: "", metric: "traces", agg: "count", group_by: "none", chart: "line", hours: 24, query: "", ...(w0 || {}) };
  openDrawer(`<div class="dr-h"><h2 style="margin:0">${w0 ? "Edit chart" : "Add a chart"}</h2></div>
    <div class="grid g2 mt"><label class="fld">Metric<select id="we-m">${DM.metrics.map(m => `<option value="${esc(m.id)}" ${m.id === w.metric ? "selected" : ""}>${esc(m.label)}</option>`).join("")}</select></label>
    <label class="fld">Calculation<select id="we-a"></select></label>
    <label class="fld">Split by<select id="we-g">${DM.groups.map(g => `<option value="${g}" ${g === w.group_by ? "selected" : ""}>${g === "none" ? "nothing (one line)" : g.replace("_", " ")}</option>`).join("")}</select></label>
    <label class="fld">Chart<select id="we-c">${Object.entries(CHART_LABEL).map(([k, l]) => `<option value="${k}" ${k === w.chart ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="fld">Time range<select id="we-h">${HOURS.map(([h, l]) => `<option value="${h}" ${h === Number(w.hours) ? "selected" : ""}>last ${l}</option>`).join("")}</select></label>
    <label class="fld">Title (optional)<input id="we-t" value="${esc(w.title)}" maxlength="80" placeholder="Automatic"></label></div>
    <label class="fld mt">Only traces matching (same search as Tracing)<input id="we-q" class="mono" value="${esc(w.query)}" placeholder="e.g. name:rag_answer  latency:>2  -status:error"></label>
    <div class="card mt"><div class="small muted" id="we-sub"></div><div id="we-prev"><p class="small muted">Preview…</p></div></div>
    <div class="row mt"><button class="btn primary" id="we-ok">${w0 ? "Update chart" : "Add to dashboard"}</button><button class="btn" id="we-cancel">Cancel</button></div>`, true);
  const read = () => ({ title: $("#we-t").value.trim(), metric: $("#we-m").value, agg: $("#we-a").value, group_by: $("#we-g").value, chart: $("#we-c").value, hours: Number($("#we-h").value), query: $("#we-q").value.trim() });
  const aggs = reset => { const m = DM.metrics.find(x => x.id === $("#we-m").value); const cur = reset ? m.aggs[0] : $("#we-a").value || w.agg;
    $("#we-a").innerHTML = m.aggs.map(a => `<option value="${a}" ${a === cur ? "selected" : ""}>${esc(DM.aggs[a])}</option>`).join(""); };
  let t = null;
  const preview = () => { clearTimeout(t); t = setTimeout(async () => { const x = read(); $("#we-sub").textContent = widgetSub(x);
    try { $("#we-prev").innerHTML = widgetBody(await api("/api/dashboards/query", { body: { project: P(), widget: x } })); } catch (e) { $("#we-prev").innerHTML = `<p class="small bad-t">${esc(e.message)}</p>`; } }, 250); };
  aggs(); preview();
  $("#we-m").onchange = () => { aggs(true); preview(); };
  ["#we-a", "#we-g", "#we-c", "#we-h"].forEach(s => $(s).onchange = preview);
  $("#we-q").oninput = preview; $("#we-t").oninput = preview;
  $("#we-cancel").onclick = closeDrawer;
  $("#we-ok").onclick = async () => { const x = read();
    try { await api("/api/dashboards/query", { body: { project: P(), widget: x } }); closeDrawer(); done(x); } catch (e) { toast(e.message, "bad"); } };
}

/* ------------------------------------------------------------------ Evaluators */
const KIND_FIELDS = {
  contains: [["words", "Words or phrases (comma separated)", "refund, sorry"], ["mode", "Pass when it has", ["any", "all"]], ["field", "Look in", ["output", "input"]]],
  not_contains: [["words", "Words or phrases (comma separated)", "guarantee, free forever"], ["field", "Look in", ["output", "input"]]],
  regex: [["pattern", "Pattern (regular expression)", "\\b\\d{3}-\\d{4}\\b"], ["should_match", "Pass when it", ["true:matches", "false:does not match"]], ["field", "Look in", ["output", "input"]]],
  length: [["min", "Minimum characters", "0"], ["max", "Maximum characters", "600"]],
  json: [["required_keys", "Required keys (comma separated, optional)", "category"]],
  latency: [["max_ms", "Slowest allowed (ms)", "4000"]],
  cost: [["max_usd", "Most expensive allowed (USD)", "0.002"]],
};
const ruleText = e => {
  const c = e.config || {};
  return { contains: `answer has ${c.mode === "all" ? "all of" : "any of"}: ${(c.words || []).join(", ")}`, not_contains: `answer avoids: ${(c.words || []).join(", ")}`,
    regex: `${c.should_match ? "matches" : "does not match"} /${c.pattern}/`, length: `${c.min}–${c.max} characters`, json: `JSON object${(c.required_keys || []).length ? ` with ${c.required_keys.join(", ")}` : ""}`,
    latency: `at most ${ms(c.max_ms)}`, cost: `at most ${usd(c.max_usd)}` }[e.kind] || e.kind;
};
V.evaluators = async () => {
  const d = await api(`/api/evaluators?project=${P()}`);
  const rate = r => r === null || r === undefined ? '<span class="muted">–</span>' : `<span class="${r < 80 ? "bad-t" : r < 95 ? "warn-t" : "ok-t"}">${pct(r)}</span>`;
  view().innerHTML = `<h1>Evaluators</h1><p class="sub">Every new trace is checked automatically. Add your own rules for what a good answer means in your product; each one becomes a score you can search, chart and alert on. No LLM needed.</p>
  <div class="card"><div class="row"><h2 style="margin:0">Your evaluators</h2><span class="flex1"></span><button class="btn primary" id="evnew">New evaluator</button></div>
    <div class="tbl-wrap mt"><table><thead><tr><th>Name</th><th>Rule</th><th>Runs on</th><th class="num">Pass rate</th><th class="num">Traces scored</th><th>On</th><th></th></tr></thead><tbody>
    ${d.custom.map(e => `<tr><td><b>${esc(e.name)}</b>${e.description ? `<div class="small muted">${esc(e.description)}</div>` : ""}</td><td class="small">${esc(ruleText(e))}</td>
      <td class="small mono">${esc(e.query || "every trace")}</td><td class="num">${rate(e.pass_rate)}</td><td class="num">${e.scored.toLocaleString()}</td>
      <td><input type="checkbox" data-evon="${esc(e.id)}" ${e.enabled ? "checked" : ""} aria-label="Run ${esc(e.name)} on new traces"></td>
      <td class="nowrap"><a class="btn sm" href="#/traces?query=${encodeURIComponent(`scores.${e.name}:<1`)}&hours=0">Failures</a> <button class="btn sm" data-evrun="${esc(e.id)}">Re-run 24 h</button> <button class="btn sm danger" data-evdel="${esc(e.id)}" data-n="${esc(e.name)}">Delete</button></td></tr>`).join("")
      || '<tr><td colspan="7" class="empty">No evaluators yet. Click New evaluator.</td></tr>'}</tbody></table></div></div>
  <div class="card mt"><h2>Built-in checks</h2><p class="small muted">Run on every trace. Pass rate over the last 24 hours.</p>
    <div class="tbl-wrap"><table><thead><tr><th>Check</th><th>What it does</th><th class="num">Checked</th><th class="num">Pass rate</th><th></th></tr></thead><tbody>
    ${d.builtin.map(b => `<tr><td><b>${esc(b.name)}</b>${b.security ? ` ${badge("security", "b-vio")}` : ""}</td><td class="small">${esc(b.description)}</td><td class="num">${b.checked.toLocaleString()}</td><td class="num">${rate(b.pass_rate)}</td>
      <td><a class="btn sm" href="#/traces?query=${encodeURIComponent(`failed:${b.name}`)}&hours=24">Failures</a></td></tr>`).join("")}</tbody></table></div></div>`;
  $("#evnew").onclick = () => evaluatorEditor(d.kinds);
  $$("[data-evon]").forEach(c => c.onchange = async () => { const by = needName(); if (!by) { c.checked = !c.checked; return; }
    await api(`/api/evaluators/${c.dataset.evon}/toggle`, { body: { project: P(), enabled: c.checked, by } }); toast(c.checked ? "Runs on new traces again" : "Paused", "ok"); });
  $$("[data-evrun]").forEach(b => b.onclick = async () => { const by = needName(); if (!by) return; b.disabled = true;
    try { const r = await api(`/api/evaluators/${b.dataset.evrun}/run`, { body: { project: P(), hours: 24, by } }); toast(`Scored ${r.evaluated} traces: ${r.passed} passed`, "ok"); V.evaluators(); } catch (e) { toast(e.message, "bad"); b.disabled = false; } });
  $$("[data-evdel]").forEach(b => b.onclick = async () => { const by = needName(); if (!by || !confirm(`Delete ${b.dataset.n}? Its scores stay on the traces.`)) return;
    await api(`/api/evaluators/${b.dataset.evdel}/delete`, { body: { project: P(), by } }); toast("Deleted", "ok"); V.evaluators(); });
};
function evaluatorEditor(kinds) {
  openDrawer(`<div class="dr-h"><h2 style="margin:0">New evaluator</h2></div>
    <p class="small muted">Describe what a good trace looks like. Test it on recent traffic first, then create it: it scores the last 24 hours and every new trace that matches.</p>
    <div class="grid g2"><label class="fld">Name (becomes the score name)<input id="ev-n" placeholder="no_refund_promises" maxlength="64"></label>
    <label class="fld">Rule<select id="ev-k">${Object.entries(kinds).map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("")}</select></label></div>
    <div class="grid g2 mt" id="ev-cfg"></div>
    <label class="fld mt">Runs on traces matching (empty = every trace)<input id="ev-q" class="mono" placeholder="e.g. name:rag_answer"></label>
    <label class="fld mt">Description (optional)<input id="ev-d" maxlength="300" placeholder="Why this matters"></label>
    <div class="row mt"><button class="btn" id="ev-test">Test on 20 recent traces</button><button class="btn primary" id="ev-save">Create evaluator</button></div>
    <div id="ev-res" class="mt"></div>`, true);
  const cfgUI = () => { $("#ev-cfg").innerHTML = KIND_FIELDS[$("#ev-k").value].map(([k, l, ph]) => Array.isArray(ph)
      ? `<label class="fld">${l}<select data-cfg="${k}">${ph.map(o => { const [v, t] = o.split(":"); return `<option value="${v}">${esc(t || v)}</option>`; }).join("")}</select></label>`
      : `<label class="fld">${l}<input data-cfg="${k}" placeholder="${esc(ph)}" ${["min", "max", "max_ms", "max_usd"].includes(k) ? 'inputmode="decimal"' : ""}></label>`).join(""); };
  const body = () => { const config = {}; $$("[data-cfg]").forEach(i => { let v = i.value.trim(); if (v === "") return; if (i.dataset.cfg === "should_match") v = v === "true"; config[i.dataset.cfg] = v; });
    return { project: P(), name: $("#ev-n").value.trim(), kind: $("#ev-k").value, config, query: $("#ev-q").value.trim(), description: $("#ev-d").value.trim(), by: me() }; };
  cfgUI(); $("#ev-k").onchange = cfgUI;
  $("#ev-test").onclick = async () => {
    try { const r = await api("/api/evaluators/test", { body: { ...body(), name: body().name || "test" } });
      $("#ev-res").innerHTML = !r.tested ? '<div class="find warn">No recent traces match this search.</div>' : `<div class="find ${r.pass_rate >= 80 ? "pass" : "fail"}"><b>${r.passed} of ${r.tested} passed (${pct(r.pass_rate)})</b> <span class="small muted">Nothing was saved.</span></div>
        <div class="tbl-wrap"><table><thead><tr><th></th><th>Why</th><th>Question</th><th>Answer</th></tr></thead><tbody>${r.results.map(x => `<tr class="click" data-trace="${esc(x.trace_id)}"><td>${badge(x.value ? "pass" : "fail", x.value ? "b-ok" : "b-bad")}</td><td class="small">${esc(x.why)}</td><td class="small">${esc(x.input)}</td><td class="small muted">${esc(x.output)}</td></tr>`).join("")}</tbody></table></div>`;
    } catch (e) { $("#ev-res").innerHTML = `<div class="find fail">${esc(e.message)}</div>`; } };
  $("#ev-save").onclick = async () => { const by = needName(); if (!by) return;
    try { const r = await api("/api/evaluators", { body: { ...body(), by } }); closeDrawer(); toast(`Created. Scored ${r.backfill.evaluated} traces from the last 24 h`, "ok"); V.evaluators(); } catch (e) { toast(e.message, "bad"); } };
}

/* ------------------------------------------------------------------ Prompt playground */
const LAB = { panels: null, values: {}, info: null, prompts: [] };
const labVars = () => [...new Set(LAB.panels.flatMap(p => [...p.template.matchAll(/(?<!\{)\{([A-Za-z_][A-Za-z0-9_]{0,40})\}(?!\})/g)].map(m => m[1])))];
V.lab = async () => {
  if (!LAB.info) LAB.info = await api(`/api/lab?project=${P()}`);
  LAB.prompts = await api(`/api/prompts?project=${P()}`);
  if (!LAB.panels) {
    const rag = LAB.prompts.find(p => p.name === "rag_answer");
    const pick = v => { const x = rag && rag.versions.find(r => r.version === v); return x ? { name: "rag_answer", version: v } : null; };
    LAB.panels = [pick(2), pick(3)].filter(Boolean).map(x => ({ ...x, template: "", model: "smart-model", out: null }));
    if (!LAB.panels.length) LAB.panels = [{ name: "", version: null, template: "You are a support assistant. Answer ONLY from the context.\nContext: {context}\nQuestion: {input}\nAnswer:", model: "smart-model", out: null }];
    for (const p of LAB.panels) if (p.version) { const r = await api(`/api/prompts/${p.name}/${p.version}?project=${P()}`); p.template = r.template; p.model = LAB.info.models.some(m => m.id === r.model) ? r.model : "smart-model"; }
    LAB.values = { input: "How do I reset my password?" };
  }
  drawLab();
};
function drawLab() {
  const vars = labVars();
  const opts = LAB.prompts.flatMap(p => p.versions.map(v => `<option value="${esc(p.name)}|${v.version}">${esc(p.name)} v${v.version}${Object.entries(p.labels).filter(([, l]) => l.version === v.version).map(([k]) => ` (${k})`).join("")}</option>`)).join("");
  view().innerHTML = `<div class="row" style="align-items:flex-end"><div><h1>Prompt playground</h1><p class="sub" style="margin-bottom:0">Edit a prompt, run it on a question, and compare versions side by side. Every run is a real trace, checked by the same evaluators as production.</p></div><span class="flex1"></span>
    <button class="btn" id="lab-add" ${LAB.panels.length >= 3 ? "disabled" : ""}>+ Compare another version</button><button class="btn primary" id="lab-run">Run all <kbd>Ctrl ↵</kbd></button></div>
  ${LAB.info.connected ? `<p class="small ok-t mt">Your connected models are at the top of each Model list: they answer for real with your API key.</p>` : `<p class="small muted mt">Want real answers? <a href="#/connect">Connect your own model</a> (OpenAI, Anthropic or any OpenAI-compatible endpoint) and pick it in the Model list.</p>`}
  ${LAB.info.note ? `<p class="small muted">${esc(LAB.info.note)}</p>` : `<p class="small ok-t">Live model: ${esc(LAB.info.live_model)}</p>`}
  <div class="card mt"><h2>Variables</h2><div class="grid g2">${vars.map(v => `<label class="fld">{${esc(v)}}${v === "context" ? ' <span class="muted">(leave empty to fill it from the help-center search)</span>' : ""}
    <textarea data-var="${esc(v)}" rows="${v === "context" ? 3 : 2}" placeholder="${v === "context" ? "Filled automatically from the question" : ""}">${esc(LAB.values[v] || "")}</textarea></label>`).join("") || '<p class="small muted">This prompt has no {variables}.</p>'}</div>
    ${vars.includes("input") ? `<div class="row mt">${LAB.info.examples.map(e => `<button type="button" class="chipbtn" data-ex="${esc(e.input)}">${esc(e.input)}</button>`).join("")}</div>` : ""}</div>
  <div class="labgrid mt" style="grid-template-columns:repeat(${LAB.panels.length}, minmax(0, 1fr))">${LAB.panels.map((p, i) => `<div class="card lab-p">
    <div class="row"><b class="lab-tag">${"ABC"[i]}</b><select data-load="${i}" aria-label="Load a saved prompt" style="flex:1;min-width:0"><option value="">Load a saved prompt…</option>${opts}</select>
      <select data-model="${i}" aria-label="Model">${LAB.info.models.map(m => `<option value="${m.id}" ${m.id === p.model ? "selected" : ""}>${esc(m.label)}</option>`).join("")}</select>
      ${LAB.panels.length > 1 ? `<button class="icon-btn" data-close="${i}" aria-label="Remove">✕</button>` : ""}</div>
    <div class="small muted mt">${p.name ? `Based on ${esc(p.name)} v${esc(p.version)}${p.edited ? " · edited" : ""}` : "New prompt"}</div>
    <textarea class="mono lab-t" data-tpl="${i}" spellcheck="false" aria-label="Prompt ${"ABC"[i]}">${esc(p.template)}</textarea>
    <div class="lab-out" id="lo${i}">${p.out ? labOut(p.out) : '<p class="small muted">Run to see the answer, the checks and the cost.</p>'}</div>
    <div class="row mt"><input data-pname="${i}" value="${esc(p.name || "")}" placeholder="prompt name" style="flex:1;min-width:0" aria-label="Prompt name"><button class="btn sm" data-save="${i}">Save as new version</button></div></div>`).join("")}</div>`;
  $$("[data-var]").forEach(t => t.oninput = () => { LAB.values[t.dataset.var] = t.value; });
  $$("[data-ex]").forEach(b => b.onclick = () => { LAB.values.input = b.dataset.ex; LAB.values.context = ""; drawLab(); runLab(); });
  $$("[data-tpl]").forEach(t => { t.oninput = () => { const p = LAB.panels[t.dataset.tpl]; p.template = t.value; p.edited = true; }; t.onchange = () => { if (labVars().join() !== vars.join()) drawLab(); }; });
  $$("[data-model]").forEach(s => s.onchange = () => { LAB.panels[s.dataset.model].model = s.value; });
  $$("[data-load]").forEach(s => s.onchange = async () => { if (!s.value) return; const [n, v] = s.value.split("|"); const r = await api(`/api/prompts/${n}/${v}?project=${P()}`);
    Object.assign(LAB.panels[s.dataset.load], { name: n, version: Number(v), template: r.template, edited: false, out: null, model: LAB.info.models.some(m => m.id === r.model) ? r.model : "smart-model" }); drawLab(); });
  $$("[data-close]").forEach(b => b.onclick = () => { LAB.panels.splice(Number(b.dataset.close), 1); drawLab(); });
  $$("[data-save]").forEach(b => b.onclick = async () => { const p = LAB.panels[b.dataset.save], by = needName(); if (!by) return; const name = $(`[data-pname="${b.dataset.save}"]`).value.trim();
    try { const r = await api("/api/prompts", { body: { project: P(), name, template: p.template, model: String(p.model).split("::").pop(), note: "from the prompt playground", by } });
      Object.assign(p, { name, version: r.version, edited: false }); LAB.prompts = await api(`/api/prompts?project=${P()}`); toast(`Saved ${name} v${r.version}. Run an experiment on Datasets & Experiments before promoting it.`, "ok"); drawLab(); } catch (e) { toast(e.message, "bad"); } });
  $("#lab-add").onclick = () => { const last = LAB.panels[LAB.panels.length - 1]; LAB.panels.push({ ...last, out: null }); drawLab(); };
  $("#lab-run").onclick = runLab;
}
function labOut(o) {
  if (o.error) return `<div class="find fail">${esc(o.error)}</div>`;
  const failed = o.checks.filter(c => !c.passed && !c.security), custom = o.custom || [];
  return `<div class="lab-ans">${esc(o.answer)}</div>
    <div class="row small mt"><span>${ms(o.latency_ms)}</span><span>${(o.tokens_in || 0) + (o.tokens_out || 0)} tokens</span><span>${usd(o.cost)}</span><span class="muted">${esc(o.model)}${o.live_model ? "" : " · sample"}</span><span class="flex1"></span><a href="#" data-trace="${esc(o.trace_id)}">Open trace →</a></div>
    <div class="row mt" style="gap:6px">${failed.length ? failed.map(c => badge(`✕ ${c.label}`, "b-bad")).join("") : badge("✓ all checks passed", "b-ok")}
      ${custom.map(s => badge(`${s.value >= 1 ? "✓" : "✕"} ${s.name}`, s.value >= 1 ? "b-ok" : "b-bad")).join("")}</div>
    ${o.articles && o.articles.length ? `<div class="small muted mt">Context from: ${esc(o.articles.join(", "))}</div>` : ""}${o.note ? `<div class="small warn-t mt">${esc(o.note)}</div>` : ""}`;
}
async function runLab() {
  const btn = $("#lab-run"); if (btn) btn.disabled = true;
  await Promise.all(LAB.panels.map(async (p, i) => {
    const el = $(`#lo${i}`); if (el) el.innerHTML = '<p class="small muted">Running…</p>';
    try { p.out = await api("/api/lab/run", { body: { project: P(), template: p.template, values: LAB.values, model: p.model, prompt_name: p.name || null, base_version: p.version ? String(p.version) : null, label: `variant-${"abc"[i]}` } }); }
    catch (e) { p.out = { error: e.message }; }
    const el2 = $(`#lo${i}`); if (el2) el2.innerHTML = labOut(p.out);
  }));
  if ($("#lab-run")) $("#lab-run").disabled = false;
  refreshStatus();
}

/* ------------------------------------------------------------------ router */
async function route() {
  closeDrawer();
  const [path, qs] = location.hash.replace(/^#\/?/, "").split("?");
  renderNav();
  view().innerHTML = `<p class="muted">Loading…</p>`;
  try { await (V[path] || V[""])(new URLSearchParams(qs || "")); } catch (e) { view().innerHTML = errCard(e); }
  $("#side").classList.remove("on");
  tourAfterRender(path);
}
document.addEventListener("click", e => {
  const a = e.target.closest("[data-trace],[data-session],[data-user]");
  if (!a || e.target.closest("input,select,textarea,label")) return;
  e.preventDefault();
  if (a.dataset.trace) traceDrawer(a.dataset.trace); else if (a.dataset.session) sessionDrawer(a.dataset.session); else userDrawer(a.dataset.user);
});
document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && location.hash.startsWith("#/lab")) { e.preventDefault(); runLab(); return; }
  if (e.key === "Escape") { if ($("#palette")) closePalette(); else closeDrawer(); return; }
  if (e.target.closest("input,select,textarea") || e.ctrlKey || e.metaKey || e.altKey) return;
  const drawerOn = $("#drawer").classList.contains("on");
  if (drawerOn && $("#tv") && (e.key === "j" || e.key === "k")) { tvStep(e.key === "j" ? 1 : -1); return; }
  if (!drawerOn && location.hash.startsWith("#/review") && (e.key === "1" || e.key === "2")) {
    const b = $(`[data-rv] [data-rate="${e.key === "1" ? 1 : 0}"]`); if (b) b.click();
  }
});

/* ------------------------------------------------------------------ Go to… (Ctrl K) */
function openPalette() {
  if ($("#palette")) return;
  const pages = NAV.flatMap(([g, items]) => items.filter(x => x[4] !== "demo" || (DEMO && DEMO.demo)).map(([r, l]) => ({ label: l, hint: g, go: () => { location.hash = `#/${r}`; } })));
  const box = document.createElement("div");
  box.id = "palette"; box.className = "palette-bg";
  box.innerHTML = `<div class="palette" role="dialog" aria-label="Go to"><input id="pal-q" placeholder="Go to a page, or paste a trace id, session or user…" autocomplete="off" aria-label="Go to"><div id="pal-list" role="listbox"></div></div>`;
  document.body.appendChild(box);
  let sel = 0, items = [];
  const draw = () => {
    const q = $("#pal-q").value.trim(), ql = q.toLowerCase();
    items = pages.filter(p => !ql || p.label.toLowerCase().includes(ql));
    if (q) {
      if (/^[0-9a-f-]{6,}$/i.test(q)) items.push({ label: `Open trace ${q}`, hint: "trace", go: () => traceDrawer(q) });
      items.push({ label: `Search traces for “${q}”`, hint: "Tracing", go: () => { location.hash = `#/traces?query=${encodeURIComponent(q)}&hours=0`; } });
      if (/^sess/i.test(q)) items.push({ label: `Open session ${q}`, hint: "Sessions", go: () => sessionDrawer(q) });
      if (/^user/i.test(q)) items.push({ label: `Open user ${q}`, hint: "Users", go: () => userDrawer(q) });
    }
    sel = Math.min(sel, Math.max(0, items.length - 1));
    $("#pal-list").innerHTML = items.map((it, i) => `<button type="button" role="option" class="pal-it ${i === sel ? "on" : ""}" data-i="${i}" aria-selected="${i === sel}">${esc(it.label)}<span class="muted small">${esc(it.hint)}</span></button>`).join("") || '<div class="empty small">Nothing found</div>';
    $$("[data-i]", box).forEach(b => b.onclick = () => run(Number(b.dataset.i)));
  };
  const run = i => { const it = items[i]; closePalette(); if (it) it.go(); };
  $("#pal-q").oninput = () => { sel = 0; draw(); };
  $("#pal-q").onkeydown = e => {
    if (e.key === "ArrowDown") { sel = Math.min(items.length - 1, sel + 1); draw(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); draw(); e.preventDefault(); }
    else if (e.key === "Enter") run(sel);
  };
  box.onclick = e => { if (e.target === box) closePalette(); };
  draw(); $("#pal-q").focus();
}
function closePalette() { const p = $("#palette"); if (p) p.remove(); }
$("#drawer-bg").onclick = closeDrawer;
$("#menu").onclick = () => $("#side").classList.toggle("on");
$("#theme").onclick = () => {
  const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("lumenTheme", t); } catch { /* */ }
};
$("#operator").value = store.get("operator", "");
$("#operator").oninput = e => store.set("operator", e.target.value.trim());
$("#project").onchange = async e => { store.set("project", e.target.value); LAB.panels = null; LAB.info = null; BYO.upload = null; CFG.list = CFG.queues = null; await refreshStatus(); route(); };
window.addEventListener("hashchange", route);
async function demoBanner() {
  let d; try { d = await api("/api/demo"); } catch { return; }
  DEMO = d;
  if (!d.demo) return;
  if (!me()) { $("#operator").value = "Demo visitor"; }
  if (!location.hash) history.replaceState(null, "", "#/welcome");      // a first visit starts with what Lumen is for
  const b = document.createElement("div");
  b.className = "demo-banner";
  b.innerHTML = `<b>Live demo</b> with sample data, private to you. It resets after ${d.ttl_minutes} min without use. <button class="btn" id="demo-tour">Take the 2-minute tour</button> <button class="btn" id="demo-reset">Start over</button>`;
  $(".main").insertBefore(b, $("#ticker"));
  $("#demo-tour").onclick = () => tourGo(1);
  $("#demo-reset").onclick = async () => {
    await api("/api/demo/reset", { method: "POST" });
    try { sessionStorage.clear(); } catch { /* */ }
    location.hash = ""; location.reload();
  };
}
/* First paint: the menu and a message right away, because the API can take a while on a server that was asleep. */
renderNav(); renderFoot();
const bootSlow = setTimeout(() => {
  const b = $("#boot");
  if (b) b.innerHTML = `<b>Starting up…</b><br>The demo server goes to sleep when nobody uses it, and takes up to a minute to wake. This page will load by itself.`;
}, 3000);
(async () => {
  try { await demoBanner(); renderNav(); renderFoot(); [META] = await Promise.all([api("/api/meta"), loadProjects()]); }
  catch (e) { clearTimeout(bootSlow); view().innerHTML = errCard(e); return; }
  await refreshStatus(); clearTimeout(bootSlow); startEvents(); route(); setInterval(refreshStatus, 20000);
})();
