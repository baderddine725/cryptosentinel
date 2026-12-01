// The six screens. Each view: load(state) -> data from the API, render(data, state) -> HTML,
// mount(root, data, state, ctx) -> charts + interactions. No data is computed here that the
// backend did not provide, apart from presentation (sorting, filtering, grouping).
import { breadthChart, engineChart, importanceChart, palette as C, priceScoreChart, r2Chart, stressChart, volChart } from "./charts.js";
import { chip, confidence, empty, esc, figure, fmt, icons, isNum, panel, safeUrl, scorebar, short, skeleton, spark, tag, tone } from "./ui.js";

const api = async (path) => {
  const r = await fetch(path, { headers: { Accept: "application/json" } });
  if (!r.ok) throw new Error(`${r.status} ${(await r.json().catch(() => ({}))).detail || r.statusText}`);
  return r.json();
};

const LEVELS = ["normal", "elevated", "high", "critical"];
const FEATURE_NAMES = {
  rv_60m: "Volatility · last 60 min", rv_1d: "Volatility · last 24 h", rv_5m: "Volatility · last 5 min",
  r_5m: "Return · 5 min", r_15m: "Return · 15 min", r_60m: "Return · 60 min", volume_z: "Volume vs normal",
  trades_z: "Trade count vs normal", imbalance: "Buy / sell imbalance", mkt_r_1m: "Market return · 1 min",
  mkt_rv_60m: "Market volatility · 60 min", hour_sin: "Time of day (sin)", hour_cos: "Time of day (cos)", weekend: "Weekend",
};
const statusTag = (s) => (s === "normal" ? '<span class="calm">Normal</span>'
  : tag(s, { anomaly: "Anomaly", watch: "Watch", rule: "Rule" }[s] || s));

// ---------------------------------------------------------------- shared blocks
function regime(sum) {
  const r = sum.risk, lvl = r.level, i = LEVELS.indexOf(lvl);
  const color = { normal: C.pos, elevated: C.warn, high: C.neg, critical: C.neg }[lvl];
  const stress = r.stress;
  const pct = isNum(stress) ? Math.min(1, stress / 1.2) * 100 : 0;
  const fill = !isNum(stress) ? C.t4 : stress >= 1 ? C.neg : stress >= 0.9 ? C.warn : C.accent;
  return `<div class="regime">
    <div class="label">Risk regime</div>
    <div class="now"><span class="level" style="color:${color}">${esc(lvl[0].toUpperCase() + lvl.slice(1))}</span>
      <span class="muted">${esc(`${sum.counts.alerts_1h} alert${sum.counts.alerts_1h === 1 ? "" : "s"} in the last hour · ${sum.counts.anomalies_now.length} active anomal${sum.counts.anomalies_now.length === 1 ? "y" : "ies"}`)}</span></div>
    <div class="scale" style="color:${color}">
      ${LEVELS.map((l, k) => `<div class="seg-r ${k <= i ? "on" : ""}" style="${k <= i ? "" : ""}"></div>`).join("")}
      ${LEVELS.map((l, k) => `<span class="${k === i ? "on" : ""}">${l}</span>`).join("")}
    </div>
    <div class="stress">
      <div><div class="label">Stress index</div><div class="fig" style="color:${fill}">${isNum(stress) ? stress.toFixed(2) + "×" : "—"}</div>
        <div class="fig-sub">${r.stress_symbol ? `max score · ${esc(short(r.stress_symbol))}` : "highest anomaly score ÷ threshold"}</div></div>
      <div class="meter"><div class="track"><div class="fill" style="width:${pct}%;background:${fill}"></div>
        <div class="tick" style="left:${(1 / 1.2) * 100}%"></div></div>
        <div class="ticks"><span style="left:0">0</span><span style="left:${(0.5 / 1.2) * 100}%">0.5×</span><span style="left:${(1 / 1.2) * 100}%;color:var(--neg)">1.0×</span><span style="left:100%">1.2×</span></div></div>
    </div>
    <ul class="reasons">${r.reasons.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <div class="rule-txt">${esc(r.rule)}</div>
  </div>`;
}

function alertCard(a, { compact = false, open = false } = {}) {
  const c = a.context || {};
  const facts = [
    ["Move 1 min", `<span class="${tone(c.move_1m_pct)}">${fmt.pct(c.move_1m_pct)}</span>`],
    ["Move 15 min", `<span class="${tone(c.move_15m_pct)}">${fmt.pct(c.move_15m_pct)}</span>`],
    ["Size", fmt.sigma(c.ret_z)],
    ["Anomaly score", isNum(c.anomaly_score) ? fmt.n(c.anomaly_score) : "rule"],
    ["Vol forecast 60m", fmt.pct(c.forecast_vol_60m_pct, 2, false)],
    ["Explanation", `${esc(a.confidence || "—")}${confidence(a.confidence)}`],
    ["Latency", isNum(a.latency_s) ? `${a.latency_s.toFixed(2)} s` : "—"],
  ];
  const links = (a.evidence_urls || []).map((u, k) => safeUrl(u) ? `<a href="${safeUrl(u)}" target="_blank" rel="noopener noreferrer">Source ${k + 1} ${icons.ext}</a>` : "").filter(Boolean);
  const news = (a.news || []).slice(0, 6).map((n) => `<div class="story" style="grid-template-columns:56px 1fr;padding:8px 0">
      <span class="t">−${esc(n.minutes_before)}m</span><div>${safeUrl(n.url) ? `<a href="${safeUrl(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)}</a>` : esc(n.title)}
      <div class="m">${esc(n.source)}</div></div></div>`).join("");
  const kv = [["Detector", c.detector || "rule"], ["Explained by", a.by], ["Price", fmt.price(c.price)],
    ["Volume σ", fmt.sigma(c.volume_z)], ["Coin-specific σ", fmt.sigma(c.idio_z)],
    ["Coins up > 1 % (15m)", c.coins_up_over_1pct], ["Coins down > 1 % (15m)", c.coins_down_over_1pct],
    ["Vol last 60 min", fmt.pct(c.vol_last_60m_pct, 2, false)]].filter(([, v]) => v !== undefined && v !== null);
  return `<article class="card ${open ? "open" : ""}" data-id="${esc(a.id)}">
    <div class="card-h" role="button" tabindex="0" aria-expanded="${open}">
      ${tag(a.risk)}<span class="asset-n">${esc(short(a.symbol))}</span>${chip(String(a.cause || "").replace(/-/g, " "))}
      ${a.test ? tag("test", "Test") : ""}
      <span class="when"><span>${esc(fmt.hm(a.time))} UTC</span><span class="dim">${esc(fmt.ago(a.minute_ms))}</span>${compact ? "" : icons.chev}</span>
    </div>
    <div class="what">${esc(a.summary || "No explanation available.")}</div>
    ${compact ? '<div style="height:14px"></div>' : `<div class="facts">${facts.map(([k, v]) => `<div><div class="k">${esc(k)}</div><div class="v">${v}</div></div>`).join("")}</div>
    <div class="detail">
      <div><h4>Evidence · news published before the move</h4>
        ${news || '<div class="note">No news in the hour before the move: the explanation relies on market data only.</div>'}
        ${links.length ? `<h4 style="margin-top:14px">Sources cited by the explanation</h4><div class="chips">${links.join("")}</div>` : ""}</div>
      <div><h4>Why it was flagged</h4><dl class="kv">${kv.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
        <p class="note" style="margin-top:12px">Severity is set by rules (size of the move, cause, volatility outlook); the
        explanation is written by the LLM and checked: links must come from the news list, and a news-driven cause needs evidence.</p></div>
    </div>`}
  </article>`;
}

function bindCards(root) {
  root.querySelectorAll(".card .card-h").forEach((h) => {
    const toggle = () => { const c = h.parentElement; c.classList.toggle("open"); h.setAttribute("aria-expanded", c.classList.contains("open")); };
    h.addEventListener("click", toggle);
    h.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
  });
}

function assetTable(assets, threshold, sort, compact = false) {
  const cols = compact
    ? [["symbol", "Asset"], ["price", "Price"], ["move_15m", "15 min"], ["score", "Anomaly score"], ["status", "Status"], ["spark", "60 min"]]
    : [["symbol", "Asset"], ["price", "Price"], ["move_1m", "1 min"], ["move_15m", "15 min"], ["ret_z", "Move σ"],
      ["volume_z", "Volume σ"], ["score", "Anomaly score"], ["status", "Status"], ["fvol", "Vol fcst 60m"], ["lvol", "Vol 60m"], ["spark", "60 min"]];
  const rank = { anomaly: 3, watch: 2, normal: 1, rule: 0 };
  const rows = [...assets].sort((a, b) => {
    const k = sort.key, va = k === "status" ? rank[a.status] : a[k], vb = k === "status" ? rank[b.status] : b[k];
    if (k === "symbol") return sort.asc ? String(va).localeCompare(vb) : String(vb).localeCompare(va);
    return ((vb ?? -Infinity) - (va ?? -Infinity)) * (sort.asc ? -1 : 1);
  });
  const cell = (a, k) => ({
    symbol: `<td class="sym">${esc(short(a.symbol))}</td>`, price: `<td>${fmt.price(a.price)}</td>`,
    move_1m: `<td class="${tone(a.move_1m)}">${fmt.pct(a.move_1m)}</td>`, move_15m: `<td class="${tone(a.move_15m)}">${fmt.pct(a.move_15m)}</td>`,
    ret_z: `<td>${fmt.sigma(a.ret_z)}</td>`, volume_z: `<td>${fmt.sigma(a.volume_z)}</td>`,
    score: `<td>${scorebar(a.score, threshold)}</td>`, status: `<td>${statusTag(a.status)}</td>`,
    fvol: `<td>${fmt.pct(a.fvol, 2, false)}</td>`, lvol: `<td class="muted">${fmt.pct(a.lvol, 2, false)}</td>`,
    spark: `<td style="width:110px">${spark(a.spark, (a.spark?.at(-1) ?? 0) >= (a.spark?.[0] ?? 0) ? C.pos : C.neg)}</td>`,
  })[k];
  return `<div style="overflow-x:auto"><table class="data"><thead><tr>${cols.map(([k, n]) =>
    `<th data-k="${k}" class="${sort.key === k ? "sorted" + (sort.asc ? " asc" : "") : ""}">${n}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((a) => `<tr class="click" data-sym="${esc(a.symbol)}">${cols.map(([k]) => cell(a, k)).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function bindTable(root, state, rerender, onRow) {
  root.querySelectorAll("th[data-k]").forEach((th) => th.addEventListener("click", () => {
    const k = th.dataset.k;
    if (k === "spark") return;
    state.sort = state.sort.key === k ? { key: k, asc: !state.sort.asc } : { key: k, asc: k === "symbol" };
    rerender();
  }));
  root.querySelectorAll("tr[data-sym]").forEach((tr) => tr.addEventListener("click", () => onRow(tr.dataset.sym)));
}

// ---------------------------------------------------------------- e-mail subscription (double opt-in)
function subscribePanel(sub, cfg) {
  const sevs = ["high", "medium", "low"];
  const all = sub.symbols === "all";
  const msg = sub.msg ? `<div class="sub-msg ${sub.ok ? "ok" : "err"}" role="status">${esc(sub.msg)}</div>` : "";
  if (!sub.open) {
    return `<section class="panel sub-cta"><div class="panel-b" style="display:flex;align-items:center;gap:16px;flex-wrap:wrap">
      <div style="flex:1;min-width:240px"><b>Get these alerts by e-mail</b>
        <div class="note">Choose severities and assets. AWS sends a confirmation link first; every alert has an unsubscribe link.</div></div>
      ${msg}<button class="btn primary" id="sub-open">Subscribe</button></div></section>`;
  }
  return `<section class="panel"><div class="panel-h"><h2>Alert e-mails</h2><span class="sub">double opt-in via Amazon SNS · unsubscribe from any e-mail</span>
      <div class="right"><button class="icon-btn" id="sub-close" title="Close" aria-label="Close">
      <svg viewBox="0 0 24 24" fill="none" stroke-width="1.8" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div></div>
    <form class="panel-b sub-form" id="sub-form" novalidate>
      <label class="fld"><span class="label">E-mail</span>
        <input class="input" type="email" id="sub-email" name="email" autocomplete="email" required maxlength="254"
          placeholder="you@company.com" value="${esc(sub.email)}"></label>
      <input type="text" name="website" id="sub-website" tabindex="-1" autocomplete="off" class="hp" aria-hidden="true">
      <div class="fld"><span class="label">Severity</span><div class="chips">
        ${sevs.map((k) => `<button type="button" class="filter ${sub.risks.includes(k) ? "on" : ""}" data-sub-risk="${k}">
          <span class="dot" style="background:${{ high: C.neg, medium: C.warn, low: C.pos }[k]}"></span>${k[0].toUpperCase() + k.slice(1)}</button>`).join("")}</div></div>
      <div class="fld wide"><span class="label">Assets</span><div class="chips">
        <button type="button" class="filter ${all ? "on" : ""}" data-sub-sym="all">All assets</button>
        ${cfg.symbols.map((x) => `<button type="button" class="filter ${!all && sub.symbols.includes(x) ? "on" : ""}" data-sub-sym="${esc(x)}">${esc(short(x))}</button>`).join("")}</div></div>
      <div class="fld"><span class="label">Options</span><div class="chips">
        <button type="button" class="filter ${sub.tests ? "on" : ""}" id="sub-tests">Include test alerts</button></div></div>
      <div class="sub-actions">${msg}
        <button class="btn primary" type="submit" ${sub.busy ? "disabled" : ""}>${sub.busy ? "Sending…" : "Send confirmation e-mail"}</button></div>
    </form></section>`;
}

function bindSubscribe(root, s, ctx) {
  const sub = s.sub;
  const redraw = () => ctx.rerender();
  root.querySelector("#sub-open")?.addEventListener("click", () => { sub.open = true; sub.msg = ""; redraw(); });
  root.querySelector("#sub-close")?.addEventListener("click", () => { sub.open = false; sub.msg = ""; redraw(); });
  const email = root.querySelector("#sub-email");
  if (!email) return;
  email.addEventListener("input", () => { sub.email = email.value; });
  root.querySelectorAll("[data-sub-risk]").forEach((b) => b.addEventListener("click", () => {
    const k = b.dataset.subRisk;
    sub.risks = sub.risks.includes(k) ? sub.risks.filter((x) => x !== k) : [...sub.risks, k];
    redraw();
  }));
  root.querySelectorAll("[data-sub-sym]").forEach((b) => b.addEventListener("click", () => {
    const k = b.dataset.subSym;
    if (k === "all") sub.symbols = "all";
    else {
      const cur = sub.symbols === "all" ? [] : sub.symbols;
      const next = cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k];
      sub.symbols = next.length ? next : "all";
    }
    redraw();
  }));
  root.querySelector("#sub-tests").addEventListener("click", () => { sub.tests = !sub.tests; redraw(); });
  root.querySelector("#sub-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    sub.email = email.value.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(sub.email)) { sub.ok = false; sub.msg = "Please enter a valid e-mail address."; return redraw(); }
    if (!sub.risks.length) { sub.ok = false; sub.msg = "Choose at least one severity."; return redraw(); }
    sub.busy = true; sub.msg = ""; redraw();
    try {
      const r = await fetch("/api/subscribe", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: sub.email, risks: sub.risks, symbols: sub.symbols, tests: sub.tests,
          website: root.querySelector("#sub-website")?.value || "" }) });
      const d = await r.json().catch(() => ({}));
      sub.ok = r.ok;
      sub.msg = r.ok ? d.message : d.detail || "Something went wrong, please try again.";
      if (r.ok) { sub.open = false; sub.email = ""; }
    } catch {
      sub.ok = false; sub.msg = "Network error, please try again.";
    } finally {
      sub.busy = false; redraw();
    }
  });
}

const newsRow = (n) => `<div class="story"><span class="t">${esc(fmt.hm(n.time))}</span><div>
  ${safeUrl(n.url) ? `<a href="${safeUrl(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)}</a>` : esc(n.title)}
  <div class="m">${chip(n.coin === "MARKET" ? "Market" : short(n.coin))}<span>${esc(n.source)}</span><span class="dim">${esc(fmt.ago(n.published_ms))}</span>
  ${(n.linked_alerts || []).length ? `<span class="link-alert">${icons.link} cited before ${n.linked_alerts.length} alert(s)</span>` : ""}</div></div></div>`;

// ---------------------------------------------------------------- views
export const views = {
  overview: {
    title: "Overview", icon: "overview", label: "Overview",
    load: async (s) => {
      const [sum, news] = await Promise.all([api(`/api/summary?hours=${s.hours}`), api("/api/news")]);
      return { sum, news: news.news };
    },
    skeleton: () => `<div class="grid g-hero">${skeleton(330)}${skeleton(330)}</div>${skeleton(86)}<div class="grid g-1-2">${skeleton(300)}${skeleton(300)}</div>`,
    render({ sum, news }, s) {
      const c = sum.counts, v = sum.vol, st = sum.status;
      return `
      <div class="grid g-hero">
        ${panel({ body: regime(sum), cls: "hero", flush: true })}
        ${panel({ title: "Market stress", sub: `highest anomaly score across ${c.assets_live} assets ÷ alert threshold · ${s.hours} h`,
          right: `<span class="chip">UTC</span>`, body: `<div class="chart" id="ch-stress"></div>
          <div class="note">1.0× = an asset crosses the Isolation Forest alert threshold. Red dots: minutes with at least one anomalous asset.</div>` })}
      </div>
      <section class="panel"><div class="strip">
        ${figure("Active anomalies", `<span class="${c.anomalies_now.length ? "neg" : ""}">${c.anomalies_now.length}</span>`,
          c.anomalies_now.length ? esc(c.anomalies_now.map(short).join(" · ")) : "of " + c.assets_live + " assets this minute")}
        ${figure("Alerts · 24 h", `<span class="${c.alerts_high_24h ? "neg" : ""}">${c.alerts_24h}</span>`, `${c.alerts_high_24h} high · ${c.alerts_1h} in the last hour`)}
        ${figure("Breadth · 15 min", `<span class="pos">${c.breadth_up}</span><span class="dim"> / </span><span class="neg">${c.breadth_down}</span>`, "assets up / down")}
        ${figure("Volatility outlook", fmt.pct(v.forecast_avg, 2, false), `next 60 min · last hour ${fmt.pct(v.realized_avg, 2, false)}`)}
        ${figure("Detection engine", st.engine === "sagemaker" ? "SageMaker" : st.engine ? "Rule" : "—",
          isNum(st.model_share_1h) ? `${(st.model_share_1h * 100).toFixed(1)}% of the last hour scored by the model` : "")}
      </div></section>
      <div class="grid g-1-2">
        ${panel({ title: "Market breadth", sub: "15-minute move per asset", body: '<div class="chart" id="ch-breadth"></div>' })}
        ${panel({ title: "Assets", sub: "click a row to open it in Market intelligence", flush: true,
          body: `<div id="tbl">${assetTable(sum.assets, sum.threshold, s.sort, true)}</div>` })}
      </div>
      <div class="grid g-2">
        ${panel({ title: "Latest alerts", sub: "explained by the LLM agent", right: '<a href="#/risk">All alerts →</a>',
          body: sum.latest_alerts.length ? `<div style="display:flex;flex-direction:column;gap:10px">${sum.latest_alerts.slice(0, 3).map((a) => alertCard(a, { compact: true })).join("")}</div>`
            : empty("No alert yet", "Alerts appear when the anomaly model flags a minute.") })}
        ${panel({ title: "Intelligence feed", sub: "latest news, tagged by asset", right: '<a href="#/news">All news →</a>', flush: true,
          body: news.length ? news.slice(0, 6).map(newsRow).join("") : empty("No news yet") })}
      </div>`;
    },
    mount(root, { sum }, s, ctx) {
      stressChart(root.querySelector("#ch-stress"), sum.stress_series);
      breadthChart(root.querySelector("#ch-breadth"), sum.assets, 44 + 41 * sum.assets.length, (sym) => ctx.go("market", sym));
      const t = root.querySelector("#tbl");
      const bind = () => bindTable(t, s, () => { t.innerHTML = assetTable(sum.assets, sum.threshold, s.sort, true); bind(); }, (sym) => ctx.go("market", sym));
      bind();
    },
  },

  market: {
    title: "Market intelligence", icon: "market", label: "Market intelligence",
    load: async (s) => {
      const [sum, mk] = await Promise.all([api(`/api/summary?hours=${s.hours}`), api(`/api/market?symbol=${s.symbol}&hours=${s.hours}`)]);
      return { sum, mk };
    },
    skeleton: () => `${skeleton(92)}<div class="grid g-3-1">${skeleton(500)}${skeleton(500)}</div>`,
    render({ sum, mk }, s) {
      const a = sum.assets.find((x) => x.symbol === s.symbol) || {};
      const thr = sum.threshold;
      const strip = sum.assets.map((x) => `<button class="asset ${x.symbol === s.symbol ? "on" : ""}" data-sym="${esc(x.symbol)}">
        <div class="top"><span class="sym">${esc(short(x.symbol))}</span><span class="st">${x.status === "normal" ? "" : statusTag(x.status)}</span></div>
        <span class="px">${fmt.price(x.price)}</span><span class="chg ${tone(x.move_15m)}">${fmt.pct(x.move_15m)} <span class="dim">15m</span></span>
        ${spark(x.spark, (x.spark?.at(-1) ?? 0) >= (x.spark?.[0] ?? 0) ? C.pos : C.neg)}</button>`).join("");
      const prof = [
        ["Price", `${fmt.price(a.price)} <span class="dim">USDT</span>`], ["Move 1 min", `<span class="${tone(a.move_1m)}">${fmt.pct(a.move_1m)}</span>`],
        ["Move 15 min", `<span class="${tone(a.move_15m)}">${fmt.pct(a.move_15m)}</span>`], ["Move size", fmt.sigma(a.ret_z)],
        ["Volume vs normal", fmt.sigma(a.volume_z)], ["Coin-specific move", fmt.sigma(a.idio_z)],
        ["Vol forecast · 60m", fmt.pct(a.fvol, 2, false)], ["Vol realized · 60m", fmt.pct(a.lvol, 2, false)],
        ["Alerts in window", String(mk.alerts.length)],
      ];
      return `
      <div class="assets">${strip}</div>
      <div class="grid g-3-1">
        ${panel({ title: `${short(s.symbol)} · price and anomaly score`, sub: `${s.hours} h · ${mk.bucket_min > 1 ? mk.bucket_min + "-min buckets (max score kept)" : "1-min"} · UTC`,
          right: '<span class="chip">drag to zoom · double-click to reset</span>',
          body: mk.t.length ? '<div class="chart" id="ch-price"></div>' : empty("No data in this window yet", "sentinel-lite writes one row per asset per minute.") })}
        ${panel({ title: "Risk profile", sub: "latest minute", body: `
          <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px">${statusTag(a.status || "rule")}
            <span class="muted">${a.status === "anomaly" ? "flagged by the model this minute" : a.status === "watch" ? "within 10 % of the alert threshold" : a.status === "rule" ? "scored by the fallback rule" : "within normal behaviour"}</span></div>
          <div class="label">Anomaly score</div>
          <div style="margin:6px 0 16px">${scorebar(a.score, thr)}</div>
          <dl class="kv">${prof.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>
          <div class="note" style="margin-top:14px">σ = standard deviations from the asset's own recent behaviour. Threshold ${fmt.n(thr)} = 1 minute in 2,000 during training.</div>` })}
      </div>
      <div class="grid g-2">
        ${panel({ title: "Volatility · forecast vs realized", sub: "XGBoost · next 60 minutes",
          body: mk.t.length ? '<div class="chart" id="ch-vol"></div><div class="note">Each forecast is drawn at the end of the hour it predicts, next to what was realized. Shaded: the hour ahead.</div>' : empty("No forecast yet") })}
        ${panel({ title: "Market breadth", sub: "15-minute move · click a bar", body: '<div class="chart" id="ch-breadth"></div>' })}
      </div>
      ${panel({ title: "All assets", sub: "click a column to sort, a row to open it", flush: true, body: `<div id="tbl">${assetTable(sum.assets, thr, s.sort)}</div>` })}`;
    },
    mount(root, { sum, mk }, s, ctx) {
      if (mk.t.length) { priceScoreChart(root.querySelector("#ch-price"), mk); volChart(root.querySelector("#ch-vol"), mk); }
      breadthChart(root.querySelector("#ch-breadth"), sum.assets, 250, (sym) => ctx.go("market", sym));
      root.querySelectorAll(".asset").forEach((b) => b.addEventListener("click", () => ctx.go("market", b.dataset.sym)));
      const t = root.querySelector("#tbl");
      const bind = () => bindTable(t, s, () => { t.innerHTML = assetTable(sum.assets, sum.threshold, s.sort); bind(); }, (sym) => ctx.go("market", sym));
      bind();
    },
  },

  risk: {
    title: "Risk monitoring", icon: "risk", label: "Risk monitoring",
    load: async () => api("/api/alerts"),
    skeleton: () => `${skeleton(36)}${skeleton(160)}${skeleton(160)}${skeleton(160)}`,
    render({ alerts }, s, cfg) {
      const f = s.alertFilter;
      const shown = alerts.filter((a) => f.sev.includes(a.risk) && (f.asset === "all" || a.symbol === f.asset) && (f.tests || !a.test));
      const byDay = {};
      shown.forEach((a) => (byDay[fmt.day(a.time)] ||= []).push(a));
      const counts = Object.fromEntries(["high", "medium", "low"].map((k) => [k, alerts.filter((a) => a.risk === k && (f.tests || !a.test)).length]));
      return `
      ${subscribePanel(s.sub, cfg)}
      <div class="toolbar">
        ${["high", "medium", "low"].map((k) => `<button class="filter ${f.sev.includes(k) ? "on" : ""}" data-sev="${k}">
          <span class="dot" style="background:${{ high: C.neg, medium: C.warn, low: C.pos }[k]}"></span>${k[0].toUpperCase() + k.slice(1)} <span class="mono dim">${counts[k]}</span></button>`).join("")}
        <select class="filter" id="f-asset"><option value="all">All assets</option>${cfg.symbols.map((x) => `<option value="${esc(x)}" ${f.asset === x ? "selected" : ""}>${esc(short(x))}</option>`).join("")}</select>
        <button class="filter ${f.tests ? "on" : ""}" id="f-tests">Test alerts</button>
        <span class="count">${shown.length} event${shown.length === 1 ? "" : "s"} · newest first</span>
      </div>
      ${shown.length ? Object.entries(byDay).map(([day, list]) => `<div class="day">${esc(day)}</div>
        <div class="timeline">${list.map((a, k) => `<div class="event ${esc(a.risk)}"><span class="node"></span>${alertCard(a, { open: k === 0 && day === Object.keys(byDay)[0] })}</div>`).join("")}</div>`).join("")
        : panel({ body: empty("No alert matches these filters", "Alerts are raised when the Isolation Forest flags a minute, then explained by the LLM agent.") })}`;
    },
    mount(root, d, s, ctx) {
      bindCards(root);
      bindSubscribe(root, s, ctx);
      root.querySelectorAll("[data-sev]").forEach((b) => b.addEventListener("click", () => {
        const k = b.dataset.sev, sev = s.alertFilter.sev;
        s.alertFilter.sev = sev.includes(k) ? sev.filter((x) => x !== k) : [...sev, k];
        ctx.rerender();
      }));
      root.querySelector("#f-asset").addEventListener("change", (e) => { s.alertFilter.asset = e.target.value; ctx.rerender(); });
      root.querySelector("#f-tests").addEventListener("click", () => { s.alertFilter.tests = !s.alertFilter.tests; ctx.rerender(); });
    },
  },

  news: {
    title: "News intelligence", icon: "news", label: "News intelligence",
    load: async () => api("/api/news"),
    skeleton: () => `${skeleton(36)}<div class="grid g-3-1">${skeleton(520)}${skeleton(520)}</div>`,
    render({ news }, s, cfg) {
      const f = s.newsFilter;
      const shown = news.filter((n) => f === "all" || n.coin === f);
      const lead = shown.find((n) => (n.linked_alerts || []).length) || shown[0];
      const rest = shown.filter((n) => n !== lead);
      const byDay = {};
      rest.forEach((n) => (byDay[fmt.day(n.time)] ||= []).push(n));
      const coverage = [...cfg.symbols, "MARKET"].map((c) => [c, news.filter((n) => n.coin === c).length]).filter(([, k]) => k).sort((a, b) => b[1] - a[1]);
      const maxCov = Math.max(1, ...coverage.map(([, k]) => k));
      const linked = news.filter((n) => (n.linked_alerts || []).length);
      return `
      <div class="toolbar">
        ${["all", ...cfg.symbols, "MARKET"].map((c) => `<button class="filter ${f === c ? "on" : ""}" data-coin="${esc(c)}">${c === "all" ? "All" : c === "MARKET" ? "Market" : esc(short(c))}</button>`).join("")}
        <span class="count">${shown.length} stories</span>
      </div>
      <div class="grid g-3-1">
        <section class="panel">${lead ? `<div class="lead">
            <div class="kicker">${chip(lead.coin === "MARKET" ? "Market" : short(lead.coin))}<span class="muted">${esc(lead.source)} · ${esc(fmt.ago(lead.published_ms))}</span>
              ${(lead.linked_alerts || []).length ? `<span class="link-alert">${icons.link} cited before ${lead.linked_alerts.length} alert(s)</span>` : ""}</div>
            ${safeUrl(lead.url) ? `<a class="head" href="${safeUrl(lead.url)}" target="_blank" rel="noopener noreferrer">${esc(lead.title)}</a>` : `<span class="head">${esc(lead.title)}</span>`}
            <div class="note">${esc(fmt.hm(lead.time))} UTC · ${esc(fmt.day(lead.time))}</div></div>
          <div style="border-top:1px solid var(--line)">${Object.entries(byDay).map(([day, list]) =>
            `<div class="label" style="padding:14px 20px 4px">${esc(day)}</div>${list.map(newsRow).join("")}`).join("")}</div>`
          : empty("No news for this filter", "The news producer polls RSS feeds every 2 minutes.")}</section>
        <div style="display:flex;flex-direction:column;gap:20px">
          ${panel({ title: "Coverage", sub: "stories by asset", body: coverage.map(([c, k]) => `<div style="display:grid;grid-template-columns:64px 1fr 28px;gap:10px;align-items:center;margin:6px 0">
            <span class="mono" style="font-size:11.5px">${c === "MARKET" ? "Market" : esc(short(c))}</span><span style="height:4px;border-radius:2px;background:var(--s3);position:relative">
            <i style="position:absolute;inset:0 auto 0 0;width:${(k / maxCov) * 100}%;background:var(--accent);border-radius:2px"></i></span><span class="mono muted" style="text-align:right">${k}</span></div>`).join("") || empty("No coverage yet") })}
          ${panel({ title: "Connected to alerts", sub: "news seen before an alert", flush: true,
            body: linked.length ? linked.slice(0, 6).map(newsRow).join("") : empty("None yet", "Stories appear here when the agent sees them in the hour before an alert.") })}
        </div>
      </div>`;
    },
    mount(root, d, s, ctx) {
      root.querySelectorAll("[data-coin]").forEach((b) => b.addEventListener("click", () => { s.newsFilter = b.dataset.coin; ctx.rerender(); }));
    },
  },

  models: {
    title: "Model observability", icon: "models", label: "Model observability",
    load: async () => api("/api/models"),
    skeleton: () => `${skeleton(86)}<div class="grid g-2">${skeleton(520)}${skeleton(520)}</div>`,
    render({ latest, runs }) {
      if (!latest) return panel({ body: empty("No trained model yet", "Run ml/train.py on the instance, then deploy.sh serve.") });
      const v = latest.volatility || {}, a = latest.anomaly || {};
      const share = a.share_of_6sigma_moves_flagged;
      return `
      <section class="panel"><div class="strip">
        ${figure("Model run", `<span style="font-size:18px">${esc(latest.run)}</span>`, "latest training")}
        ${figure("History", `<span style="font-size:18px">${esc(String(latest.history_from).slice(0, 10))}</span>`, `→ ${esc(String(latest.history_to).slice(0, 10))} · ${(latest.symbols || []).length} assets`)}
        ${figure("Test period", `<span style="font-size:18px">${esc(String(v.train_until || "").slice(0, 10))}</span>`, "trained before, evaluated after (never seen)")}
        ${figure("Training time", `${fmt.int(latest.seconds)} s`, "on the EC2 instance · served by SageMaker")}
        ${figure("Serving", "Serverless", "endpoints cs-anomaly · cs-xgb")}
      </div></section>
      <div class="grid g-2">
        ${panel({ title: "Volatility forecasting · XGBoost", sub: "predicts realized volatility over the next 60 minutes", body: `
          <div class="strip" style="grid-template-columns:repeat(3,1fr);margin:-4px -20px 14px;border-bottom:1px solid var(--line)">
            ${figure("Test R²", fmt.n(v.test_r2), `baseline ${fmt.n(v.baseline_last_hour_r2)}`)}
            ${figure("Error reduction", `<span class="pos">−${fmt.n(v.improvement_vs_baseline_pct, 1)}%</span>`, `RMSE ${fmt.n(v.test_rmse)} vs ${fmt.n(v.baseline_last_hour_rmse)}`)}
            ${figure("Trees", fmt.int((v.best_iteration ?? -1) + 1), `${fmt.int(v.test_rows)} test rows`)}
          </div>
          <div class="label">Explained variance on unseen months · higher is better</div><div class="chart" id="ch-r2"></div>
          <div class="note" style="margin-bottom:14px">Baseline: “the next hour will be as volatile as the last one”. The model beats it by learning how volatility mean-reverts across horizons and assets.</div>
          <div class="label">What the model relies on · share of total gain</div><div class="chart" id="ch-imp"></div>` })}
        ${panel({ title: "Anomaly detection · Isolation Forest", sub: "scores how isolated each minute is from normal behaviour", body: `
          <div class="strip" style="grid-template-columns:repeat(3,1fr);margin:-4px -20px 14px;border-bottom:1px solid var(--line)">
            ${figure("Alert threshold", fmt.n(a.threshold), isNum(a.quantile) ? `top ${((1 - a.quantile) * 100).toFixed(2)}% of training minutes` : "")}
            ${figure("Alerts per day", fmt.n(a.test_alerts_per_day_all_coins, 1), "all assets, test months")}
            ${figure("≥ 6σ moves flagged", isNum(share) ? `${(share * 100).toFixed(0)}%` : "—", "big moves with normal volume pass")}
          </div>
          <div class="note" style="margin-bottom:12px">Inputs: size of the move, high–low range, volume, trade count, buy/sell imbalance, coin-specific move and 1-min return. No labels are needed: the model learns what normal looks like from ${fmt.int(a.train_rows)} training minutes.</div>
          <div class="label" style="margin-bottom:6px">Strongest anomalies in the test months</div>
          <div class="scroll-x"><table class="data"><thead><tr><th>Minute (UTC)</th><th>Asset</th><th>Score</th><th>Move σ</th><th>Volume σ</th></tr></thead><tbody>
          ${(a.top_test_anomalies || []).map((x) => `<tr><td class="mono" style="text-align:left">${esc(String(x.minute).slice(0, 16))}</td><td>${esc(short(x.symbol))}</td>
            <td>${scorebar(x.score, a.threshold)}</td><td>${fmt.sigma(x.ret_z)}</td><td>${fmt.sigma(x.volume_z)}</td></tr>`).join("")}</tbody></table></div>` })}
      </div>
      ${panel({ title: "Training history", sub: "every model run stored in the data lake (s3 models/)", flush: true, body: `
        <table class="data"><thead><tr><th>Run</th><th>History</th><th>XGBoost R²</th><th>Baseline R²</th><th>Alert threshold</th><th>Alerts / day</th><th>Training</th></tr></thead><tbody>
        ${[...runs].reverse().map((r) => `<tr><td class="sym">${esc(r.run)}${r.run === latest.run ? ' <span class="tag normal" style="margin-left:6px">serving</span>' : ""}</td>
          <td>${esc(String(r.history_from).slice(0, 10))} → ${esc(String(r.history_to).slice(0, 10))}</td><td>${fmt.n(r.r2)}</td><td class="muted">${fmt.n(r.baseline_r2)}</td>
          <td>${fmt.n(r.threshold)}</td><td>${fmt.n(r.alerts_per_day, 1)}</td><td>${fmt.int(r.seconds)} s</td></tr>`).join("")}</tbody></table>` })}
      <div class="note">Offline quality is measured once, on months the models never saw. Live operational quality (latency, coverage, fallbacks) is in System health.</div>`;
    },
    mount(root, { latest }) {
      if (!latest) return;
      const v = latest.volatility || {};
      r2Chart(root.querySelector("#ch-r2"), v.test_r2, v.baseline_last_hour_r2);
      const gain = v.feature_importance_gain || {}, total = Object.values(gain).reduce((x, y) => x + y, 0) || 1;
      const items = Object.entries(gain).map(([k, g]) => ({ name: FEATURE_NAMES[k] || k, share: g / total })).sort((a, b) => b.share - a.share);
      const top = items.slice(0, 7), rest = items.slice(7).reduce((x, r) => x + r.share, 0);
      importanceChart(root.querySelector("#ch-imp"), rest > 0 ? [...top, { name: `${items.length - 7} other features`, share: rest, other: true }] : top);
    },
  },

  health: {
    title: "System health", icon: "health", label: "System health",
    load: async (s) => api(`/api/health?hours=${s.hours}`),
    skeleton: () => `${skeleton(86)}<div class="grid g-3-1">${skeleton(300)}${skeleton(300)}</div>`,
    render(h, s) {
      const st = h.status, lake = h.lake || {};
      const kl = lake["prices.klines"] || {}, nw = lake["news.raw"] || {};
      const stateCls = { live: "pos", delayed: "warn", offline: "neg" }[st.state] || "";
      return `
      <section class="panel"><div class="strip">
        ${figure("Pipeline", `<span class="${stateCls}">${esc((st.state || "offline").replace(/^./, (c) => c.toUpperCase()))}</span>`, isNum(st.lag_s) ? `${st.lag_s} s since the last closed minute` : "no data")}
        ${figure("Model coverage", isNum(h.model_share) ? `${(h.model_share * 100).toFixed(1)}%` : "—", `rows scored by SageMaker · ${s.hours} h`)}
        ${figure("Rows recorded", fmt.int(h.rows), `${fmt.int(h.minutes)} minutes · cs-live`)}
        ${figure("Data lake", fmt.int(kl.files_today), `candle files today · last ${esc(fmt.ago(kl.last_ms))}`)}
        ${figure("News ingestion", esc(fmt.ago(h.news_last_ms)), `latest story · ${fmt.int(nw.files_today)} raw files today`)}
      </div></section>
      <div class="grid g-3-1">
        ${panel({ title: "Detection engine over time", sub: "rows scored by the SageMaker endpoint vs the fallback rule",
          body: h.engine_timeline.length ? '<div class="chart" id="ch-engine"></div><div class="note">The fallback rule only scores a minute when the endpoint fails twice in a row (serverless cold start).</div>' : empty("No rows yet") })}
        ${panel({ title: "Asset freshness", sub: "newest minute per asset", flush: true, body: `<table class="data"><thead><tr><th>Asset</th><th>Last minute</th><th>Lag</th></tr></thead><tbody>
          ${h.per_coin.map((c) => `<tr><td class="sym">${esc(short(c.symbol))}</td><td>${esc(fmt.hm(c.last))} UTC</td>
          <td class="${isNum(c.lag_s) && c.lag_s > 180 ? "warn" : ""}">${isNum(c.lag_s) ? c.lag_s + " s" : "—"}</td></tr>`).join("")}</tbody></table>` })}
      </div>
      ${panel({ title: "Architecture", sub: "what runs where", body: `<div class="kv" style="grid-template-columns:200px 1fr;gap:10px 20px">
        <dt>Ingestion</dt><dd style="text-align:left">Binance WebSocket + RSS/CryptoPanic → Kafka on EC2</dd>
        <dt>Data lake</dt><dd style="text-align:left">S3 raw zone, one file per topic per minute · 12-month history</dd>
        <dt>Detection</dt><dd style="text-align:left">Isolation Forest on SageMaker serverless (cs-anomaly) · rule fallback</dd>
        <dt>Forecasting</dt><dd style="text-align:left">XGBoost on SageMaker serverless (cs-xgb)</dd>
        <dt>Explanation</dt><dd style="text-align:left">LLM agent, checked against the news list · e-mail via SNS</dd>
        <dt>Serving</dt><dd style="text-align:left">DynamoDB cs-live / cs-alerts / cs-news → this application</dd></div>` })}`;
    },
    mount(root, h) {
      if (h.engine_timeline.length) engineChart(root.querySelector("#ch-engine"), h.engine_timeline);
    },
  },
};
