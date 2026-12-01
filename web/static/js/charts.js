// Plotly charts with one visual language. Times arrive as UTC strings "YYYY-MM-DD HH:MM:SS",
// which Plotly plots as-is: every visitor reads UTC.

const C = {
  accent: "#4CC2FF", accent2: "#8B93FF", pos: "#22C38E", warn: "#F2A93B", neg: "#F0524F",
  t1: "#E8ECF2", t2: "#A3ACBB", t3: "#6E7889", t4: "#4B5465", grid: "#18202B", line: "#1F2633", s2: "#151A23",
};
export { C as palette };

const FONT = "Inter, ui-sans-serif, system-ui, sans-serif";
const MONO = "JetBrains Mono, ui-monospace, monospace";

function base(extra = {}) {
  return {
    paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
    font: { family: FONT, size: 11, color: C.t3 },
    margin: { l: 52, r: 16, t: 10, b: 30 },
    showlegend: false, hovermode: "x unified", dragmode: "zoom",
    hoverlabel: { bgcolor: C.s2, bordercolor: C.line, font: { family: MONO, size: 11, color: C.t1 }, align: "left" },
    xaxis: axisX(), yaxis: axisY(),
    ...extra,
  };
}
function axisX(extra = {}) {
  return { type: "date", showgrid: false, zeroline: false, showline: true, linecolor: C.line, ticks: "outside",
    tickcolor: C.line, ticklen: 4, tickfont: { family: MONO, size: 10.5, color: C.t3 }, tickformat: "%H:%M",
    hoverformat: "%d %b %H:%M UTC", nticks: 9, spikemode: "across", spikethickness: 1, spikecolor: C.t4,
    spikedash: "dot", showspikes: true, ...extra };
}
function axisY(extra = {}) {
  return { showgrid: true, gridcolor: C.grid, zeroline: false, showline: false, ticks: "", automargin: true,
    tickfont: { family: MONO, size: 10.5, color: C.t3 }, nticks: 5, ...extra };
}
const CONFIG = { displayModeBar: false, responsive: true, scrollZoom: false, doubleClick: "reset" };

export function draw(el, traces, layout) {
  if (!el) return;
  if (!window.Plotly) { el.innerHTML = '<div class="empty">Charts unavailable (Plotly did not load).</div>'; return; }
  window.Plotly.react(el, traces, layout, CONFIG);
}

// ---------------------------------------------------------------- overview: market stress
export function stressChart(el, series, height = 268) {
  const t = series.map((p) => p.t), r = series.map((p) => p.ratio);
  const events = series.filter((p) => p.anomalies > 0);
  draw(el, [
    { x: t, y: r, type: "scatter", mode: "lines", line: { color: C.accent, width: 1.6, shape: "spline", smoothing: 0.4 },
      fill: "tozeroy", fillcolor: "rgba(76,194,255,0.07)", connectgaps: false,
      hovertemplate: "stress %{y:.2f}× threshold<extra></extra>" },
    { x: events.map((p) => p.t), y: events.map((p) => p.ratio), type: "scatter", mode: "markers", cliponaxis: false,
      marker: { color: C.neg, size: 9, line: { color: "#0B0E13", width: 2 } },
      hovertemplate: "%{customdata} coin(s) anomalous<extra></extra>", customdata: events.map((p) => p.anomalies) },
  ], base({
    height, margin: { l: 40, r: 12, t: 8, b: 26 },
    yaxis: axisY({ range: [Math.max(0, Math.min(...r.filter((x) => x != null), 0.9) - 0.08),
      Math.max(1.12, ...r.filter((x) => x != null)) + 0.06], tickformat: ".1f", ticksuffix: "×" }),
    shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: 1, y1: 1, line: { color: C.neg, width: 1, dash: "dot" } },
      { type: "rect", xref: "paper", x0: 0, x1: 1, y0: 0.9, y1: 1, fillcolor: "rgba(242,169,59,0.06)", line: { width: 0 } }],
    annotations: [{ xref: "paper", x: 0, y: 1, yanchor: "bottom", xanchor: "left", showarrow: false,
      text: "alert threshold 1.0×", font: { size: 10, color: C.neg, family: FONT }, bgcolor: "#10141B" }],
  }));
}

// ---------------------------------------------------------------- market: price + anomaly score
export function priceScoreChart(el, d, height = 460) {
  const lo = Math.min(...d.price.filter((x) => x != null)), hi = Math.max(...d.price.filter((x) => x != null));
  const pad = (hi - lo) * 0.08 || hi * 0.001;
  const anomalyIdx = d.anomaly.map((a, i) => (a ? i : -1)).filter((i) => i >= 0);
  const ruleIdx = d.rule.map((a, i) => (a ? i : -1)).filter((i) => i >= 0);
  const thr = d.threshold;
  const traces = [
    { x: d.t, y: d.price, type: "scatter", mode: "lines", line: { color: C.accent, width: 1.7 }, name: "price",
      fill: "tozeroy", fillcolor: "rgba(76,194,255,0.06)", yaxis: "y", hovertemplate: "%{y:,.6g} USDT<extra></extra>" },
    { x: d.t, y: d.score, type: "scatter", mode: "lines", line: { color: C.accent2, width: 1.3 }, yaxis: "y2",
      name: "score", connectgaps: false, hovertemplate: "score %{y:.3f}<extra></extra>" },
    { x: anomalyIdx.map((i) => d.t[i]), y: anomalyIdx.map((i) => d.score[i]), type: "scatter", mode: "markers",
      yaxis: "y2", marker: { color: C.neg, size: 7, line: { color: "#0B0E13", width: 1.5 } }, hoverinfo: "skip" },
    { x: ruleIdx.map((i) => d.t[i]), y: ruleIdx.map(() => 0.31), type: "scatter", mode: "markers", yaxis: "y2",
      marker: { symbol: "line-ns-open", color: C.warn, size: 7, line: { width: 1.5 } },
      hovertemplate: "rule fallback<extra></extra>" },
  ];
  const shapes = [], annotations = [];
  (d.alerts || []).forEach((a) => {
    const col = a.risk === "high" ? C.neg : a.risk === "medium" ? C.warn : C.pos;
    shapes.push({ type: "line", x0: a.time, x1: a.time, xref: "x", yref: "paper", y0: 0, y1: 1,
      line: { color: col, width: 1, dash: "dot" }, opacity: a.test ? 0.45 : 0.9 });
    annotations.push({ x: a.time, xref: "x", y: 1, yref: "paper", yanchor: "bottom", showarrow: false,
      text: `${a.test ? "test · " : ""}${a.risk}`, font: { size: 9.5, color: col, family: FONT },
      bgcolor: "#0B0E13", borderpad: 2 });
  });
  if (thr) {
    shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, yref: "y2", y0: thr, y1: thr, line: { color: C.neg, width: 1, dash: "dot" } });
    annotations.push({ xref: "paper", x: 0, yref: "y2", y: thr, xanchor: "left", yanchor: "bottom", showarrow: false,
      text: `alert threshold ${thr.toFixed(3)}`, font: { size: 10, color: C.neg, family: FONT } });
  }
  const scores = d.score.filter((x) => x != null);
  draw(el, traces, base({
    height, margin: { l: 64, r: 16, t: 18, b: 30 },
    xaxis: axisX({ anchor: "y2" }),
    yaxis: axisY({ domain: [0.36, 1], range: [lo - pad, hi + pad], tickformat: ",.6~g" }),
    yaxis2: axisY({ domain: [0, 0.27], range: [0.28, Math.max(thr ? thr + 0.06 : 0.8, ...(scores.length ? scores : [0.5])) + 0.02],
      tickformat: ".2f", nticks: 3 }),
    shapes, annotations: [...annotations,
      { xref: "paper", x: 0, yref: "paper", y: 0.285, xanchor: "left", showarrow: false, text: "ANOMALY SCORE · ISOLATION FOREST",
        font: { size: 9.5, color: C.t4, family: FONT } }],
  }));
}

// ---------------------------------------------------------------- volatility forecast vs realized
export function volChart(el, d, height = 250) {
  const shift = (t) => { const x = new Date(t.replace(" ", "T") + "Z"); x.setUTCMinutes(x.getUTCMinutes() + 60);
    return x.toISOString().slice(0, 19).replace("T", " "); };
  const fT = [], fV = [];
  d.t.forEach((t, i) => { if (d.fvol[i] != null) { fT.push(shift(t)); fV.push(d.fvol[i]); } });
  const now = d.t[d.t.length - 1];
  draw(el, [
    { x: d.t, y: d.lvol, type: "scatter", mode: "lines", line: { color: C.t2, width: 1.4 }, name: "Realized",
      hovertemplate: "realized %{y:.3f}%<extra></extra>" },
    { x: fT, y: fV, type: "scatter", mode: "lines", line: { color: C.accent, width: 1.5, dash: "dot" }, name: "Forecast",
      hovertemplate: "forecast %{y:.3f}%<extra></extra>" },
  ], base({
    height, showlegend: true, legend: { orientation: "h", x: 0, y: 1.12, font: { size: 11, color: C.t2 }, bgcolor: "rgba(0,0,0,0)" },
    margin: { l: 52, r: 16, t: 26, b: 30 },
    yaxis: axisY({ ticksuffix: "%", tickformat: ".2f", rangemode: "tozero" }),
    shapes: now ? [{ type: "rect", xref: "x", x0: now, x1: shift(now), yref: "paper", y0: 0, y1: 1,
      fillcolor: "rgba(76,194,255,0.05)", line: { width: 0 } },
      { type: "line", xref: "x", x0: now, x1: now, yref: "paper", y0: 0, y1: 1, line: { color: C.t4, width: 1, dash: "dot" } }] : [],
    annotations: now ? [{ x: now, xref: "x", y: 1, yref: "paper", xanchor: "left", yanchor: "top", showarrow: false,
      text: " next hour →", font: { size: 10, color: C.t3 } }] : [],
  }));
}

// ---------------------------------------------------------------- market breadth (15-min moves)
export function breadthChart(el, assets, height = 250, onClick) {
  const rows = [...assets].filter((a) => a.move_15m != null).sort((a, b) => a.move_15m - b.move_15m);
  const m = Math.max(0.1, ...rows.map((a) => Math.abs(a.move_15m))) * 1.15;
  draw(el, [{
    type: "bar", orientation: "h", y: rows.map((a) => a.symbol.replace(/USDT$/, "")), x: rows.map((a) => a.move_15m),
    marker: { color: rows.map((a) => (a.move_15m >= 0 ? C.pos : C.neg)), opacity: 0.85 },
    hovertemplate: "%{y}  %{x:+.2f}% in 15 min<extra></extra>", customdata: rows.map((a) => a.symbol),
  }], base({
    height, hovermode: "closest", margin: { l: 52, r: 16, t: 6, b: 26 }, bargap: 0.35,
    xaxis: axisY({ ticksuffix: "%", tickformat: m > 1 ? "+.1f" : "+.2f", zeroline: true, zerolinecolor: C.t4, showgrid: true, nticks: 5, range: [-m, m] }),
    yaxis: { tickfont: { family: MONO, size: 10.5, color: C.t2 }, showgrid: false, fixedrange: true },
  }));
  if (onClick && el.on) { el.removeAllListeners?.("plotly_click"); el.on("plotly_click", (e) => onClick(e.points[0].customdata)); }
}

// ---------------------------------------------------------------- models
export function r2Chart(el, model, baseline, height = 120) {
  draw(el, [{
    type: "bar", orientation: "h", y: ["Baseline · last hour", "XGBoost"], x: [baseline, model],
    marker: { color: [C.t4, C.accent] }, text: [baseline, model].map((v) => v?.toFixed(3)), textposition: "outside",
    textfont: { family: MONO, size: 11, color: C.t1 }, hovertemplate: "%{y}: R² %{x:.3f}<extra></extra>", cliponaxis: false,
  }], base({
    height, hovermode: "closest", margin: { l: 130, r: 40, t: 4, b: 24 }, bargap: 0.45,
    xaxis: axisY({ range: [0, 1], tickformat: ".1f", showgrid: true, nticks: 6 }),
    yaxis: { tickfont: { family: FONT, size: 11.5, color: C.t2 }, fixedrange: true },
  }));
}

export function importanceChart(el, items, height) {
  const rows = [...items].reverse();          // given most important first; Plotly draws bottom-up
  draw(el, [{
    type: "bar", orientation: "h", y: rows.map((r) => r.name), x: rows.map((r) => r.share),
    marker: { color: rows.map((r, i) => (r.other ? C.t4 : i >= rows.length - 3 ? C.accent : "rgba(76,194,255,0.35)")) },
    hovertemplate: "%{y}: %{x:.1%} of total gain<extra></extra>",
  }], base({
    height: height || 26 * rows.length + 40, hovermode: "closest", margin: { l: 170, r: 16, t: 4, b: 24 }, bargap: 0.4,
    xaxis: axisY({ tickformat: ".0%", showgrid: true, nticks: 5 }),
    yaxis: { tickfont: { family: FONT, size: 11.5, color: C.t2 }, fixedrange: true },
  }));
}

// ---------------------------------------------------------------- health: engine coverage
export function engineChart(el, timeline, height = 340) {
  const t = timeline.map((p) => p.t);
  draw(el, [
    { type: "bar", x: t, y: timeline.map((p) => p.model), name: "SageMaker", marker: { color: C.accent },
      hovertemplate: "%{y} rows scored by SageMaker<extra></extra>" },
    { type: "bar", x: t, y: timeline.map((p) => p.rule), name: "Rule fallback", marker: { color: C.warn },
      hovertemplate: "%{y} rows by the fallback rule<extra></extra>" },
  ], base({
    height, barmode: "stack", bargap: 0.25, showlegend: true,
    legend: { orientation: "h", x: 0, y: 1.14, font: { size: 11, color: C.t2 } }, margin: { l: 44, r: 16, t: 26, b: 30 },
    yaxis: axisY({ nticks: 4 }),
  }));
}
