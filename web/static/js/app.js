// Shell: routing (#/view[/SYMBOL]), shared state, command bar, polling (60 s) and connectivity.
import { esc, fmt, icons, isNum } from "./ui.js";
import { views } from "./views.js";

const ORDER = ["overview", "market", "risk", "news", "models", "health"];
const GROUPS = { overview: "Monitor", models: "Engineering" };
const REFRESH_MS = 60_000;

const state = {
  view: "overview", symbol: "BTCUSDT", hours: 6,
  sort: { key: "score", asc: false },
  alertFilter: { sev: ["high", "medium", "low"], asset: "all", tests: true },
  newsFilter: "all",
  sub: { open: false, email: "", risks: ["high", "medium"], symbols: "all", tests: false, busy: false, msg: "", ok: false },
};
let cfg = { symbols: [], windows: [1, 3, 6, 12, 24, 48] };
let current = null;        // { view, data }
let lastStatus = null;     // { data_ms, state, engine, model_share_1h }
let lastOk = null;
let inflight = 0;

const $ = (id) => document.getElementById(id);

function readHash() {
  const [, v, sym] = (location.hash || "#/overview").split("/");
  state.view = ORDER.includes(v) ? v : "overview";
  if (sym && cfg.symbols.includes(sym)) state.symbol = sym;
}

function go(view, symbol) {
  if (symbol) state.symbol = symbol;
  const h = `#/${view}${view === "market" ? "/" + state.symbol : ""}`;
  if (location.hash !== h) location.hash = h; else load();
}

// ---------------------------------------------------------------- chrome
function buildNav() {
  $("nav").innerHTML = ORDER.map((k) => `${GROUPS[k] ? `<div class="nav-label">${GROUPS[k]}</div>` : ""}
    <a href="#/${k}" data-v="${k}" title="${esc(views[k].label)}">${icons[views[k].icon]}<span>${esc(views[k].label)}</span>
    ${k === "risk" ? '<span class="badge" id="risk-badge" hidden></span>' : ""}</a>`).join("");
  $("window").innerHTML = cfg.windows.map((h) => `<button data-h="${h}">${h}h</button>`).join("");
  $("window").addEventListener("click", (e) => {
    const h = Number(e.target.dataset.h);
    if (h && h !== state.hours) { state.hours = h; markWindow(); load(); }
  });
  $("refresh").addEventListener("click", () => load(true));
  markWindow();
}

function markWindow() {
  $("window").querySelectorAll("button").forEach((b) => b.classList.toggle("on", Number(b.dataset.h) === state.hours));
}

function markNav() {
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.v === state.view));
  const v = views[state.view];
  $("title").innerHTML = state.view === "market"
    ? `${esc(v.title)} <span class="crumb">/ ${esc(state.symbol.replace(/USDT$/, ""))}</span>` : esc(v.title);
  document.title = `${v.title} · CryptoSentinel`;
}

function paintStatus() {
  const s = lastStatus;
  const st = s?.state || (lastOk ? "delayed" : "connecting");
  $("st-dot").className = `dot ${st === "live" ? "live" : st === "delayed" ? "delayed" : st === "offline" ? "offline" : ""}`;
  $("st-text").textContent = { live: "Live", delayed: "Delayed", offline: "Offline", connecting: "Connecting" }[st] || st;
  $("st-fresh").textContent = isNum(s?.data_ms) ? fmt.ago(s.data_ms + 60_000) : "—";
  $("st-engine").textContent = !s?.engine ? "—" : s.engine === "sagemaker"
    ? `SageMaker${isNum(s.model_share_1h) ? " · " + (s.model_share_1h * 100).toFixed(0) + "%" : ""}` : "Rule fallback";
  $("st-last").textContent = s?.data_time ? `${s.data_time.slice(11, 16)} UTC` : "—";
}

function banner(msg) {
  const b = $("banner");
  b.textContent = msg || "";
  b.classList.toggle("show", Boolean(msg));
}

async function refreshStatus() {
  try {
    const sum = await fetch(`/api/summary?hours=${state.hours}`).then((r) => (r.ok ? r.json() : Promise.reject(r.status)));
    lastStatus = sum.status;
    $("foot-run").textContent = sum.model_run ? `model run ${sum.model_run}` : "";
    const badge = $("risk-badge");
    if (badge) { badge.hidden = !sum.counts.alerts_1h; badge.textContent = sum.counts.alerts_1h; }
    paintStatus();
    return sum;
  } catch { return null; }
}

// ---------------------------------------------------------------- views
function render() {
  const v = views[state.view];
  const root = $("view");
  root.innerHTML = v.render(current.data, state, cfg);
  v.mount?.(root, current.data, state, { go, rerender: render });
}

async function load(manual = false) {
  readHash();
  markNav();
  const v = views[state.view];
  const root = $("view");
  const changed = !current || current.view !== `${state.view}:${state.symbol}:${state.hours}`;
  if (changed) { root.innerHTML = v.skeleton(); root.style.animation = "none"; void root.offsetWidth; root.style.animation = ""; }
  const ticket = ++inflight;
  if (manual) $("refresh").classList.add("spin");
  try {
    const [data] = await Promise.all([v.load(state), refreshStatus()]);
    if (ticket !== inflight) return;              // a newer navigation won
    current = { view: `${state.view}:${state.symbol}:${state.hours}`, data };
    lastOk = Date.now();
    banner("");
    const y = window.scrollY;
    // background refresh: never re-render under someone who is filling in a form
    if (!changed && !manual && document.activeElement?.closest?.("#view form")) return;
    render();
    if (!changed) window.scrollTo(0, y);          // background refresh keeps the reading position
  } catch (e) {
    if (ticket !== inflight) return;
    const when = lastOk ? ` Showing data from ${new Date(lastOk).toISOString().slice(11, 16)} UTC.` : "";
    banner(`Connection to the data service failed (${e.message || e}). Retrying every minute.${when}`);
    if (changed) root.innerHTML = `<section class="panel"><div class="empty">${icons.inbox}<b>Data unavailable</b>
      <div>The serving layer did not answer. The page retries automatically.</div></div></section>`;
  } finally {
    $("refresh").classList.remove("spin");
  }
}

async function start() {
  try { cfg = await fetch("/api/config").then((r) => r.json()); } catch { /* keep defaults */ }
  readHash();
  buildNav();
  window.addEventListener("hashchange", () => load());
  window.addEventListener("resize", () => { if (window.Plotly) document.querySelectorAll(".js-plotly-plot").forEach((p) => window.Plotly.Plots.resize(p)); });
  setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
  setInterval(paintStatus, 1000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && lastOk && Date.now() - lastOk > REFRESH_MS) load(); });
  load();
}

start();
