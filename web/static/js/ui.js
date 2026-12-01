// Formatting, escaping, icons and small HTML components. Every string that comes from the
// API (LLM text, news titles, URLs) goes through esc()/safeUrl(): the page is public.

export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

export const safeUrl = (u) => (/^https?:\/\//i.test(String(u || "")) ? esc(u) : null);

export const short = (s) => String(s || "").replace(/USDT$/, "");
export const isNum = (x) => typeof x === "number" && Number.isFinite(x);

export const fmt = {
  price(x) {
    if (!isNum(x)) return "—";
    const d = x >= 1000 ? 2 : x >= 1 ? 4 : x >= 0.01 ? 5 : 8;
    return x.toLocaleString("en-US", { minimumFractionDigits: Math.min(d, 2), maximumFractionDigits: d });
  },
  pct: (x, d = 2, signed = true) => (isNum(x) ? `${signed && x > 0 ? "+" : ""}${x.toFixed(d)}%` : "—"),
  sigma: (x) => (isNum(x) ? `${x > 0 ? "+" : ""}${x.toFixed(1)}σ` : "—"),
  n: (x, d = 3) => (isNum(x) ? x.toFixed(d) : "—"),
  int: (x) => (isNum(x) ? x.toLocaleString("en-US") : "—"),
  ago(ms) {
    if (!isNum(ms)) return "—";
    const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
    if (s < 60) return `${s}s ago`;
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    if (s < 172800) return `${Math.floor(s / 3600)}h ago`;
    return `${Math.floor(s / 86400)}d ago`;
  },
  hm: (t) => (t ? String(t).slice(11, 16) : "—"),            // "YYYY-MM-DD HH:MM:SS" (UTC) -> HH:MM
  day(t) {
    if (!t) return "";
    const d = new Date(String(t).replace(" ", "T") + "Z");
    return d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
  },
};
export const tone = (x) => (!isNum(x) || x === 0 ? "" : x > 0 ? "pos" : "neg");

const I = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
export const icons = {
  overview: I('<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="4" rx="1.5"/><rect x="13.5" y="10.5" width="7" height="10" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/>'),
  market: I('<path d="M3.5 19.5h17"/><path d="M5 15l4-5 3.5 3L18 6"/><path d="M14.5 6H18v3.5"/>'),
  risk: I('<path d="M12 3.5l8 3v5.2c0 4.3-3.3 7.6-8 8.8-4.7-1.2-8-4.5-8-8.8V6.5l8-3z"/><path d="M12 8.5v4.2"/><path d="M12 15.8h.01"/>'),
  news: I('<rect x="3.5" y="4.5" width="14" height="15" rx="1.5"/><path d="M17.5 8.5h3v9.5a1.5 1.5 0 0 1-3 0"/><path d="M7 8.5h7M7 12h7M7 15.5h4"/>'),
  models: I('<circle cx="6" cy="6" r="2.2"/><circle cx="18" cy="6" r="2.2"/><circle cx="12" cy="18" r="2.2"/><path d="M7.6 7.6l3.2 8.3M16.4 7.6l-3.2 8.3M8.2 6h7.6"/>'),
  health: I('<path d="M3.5 12h4l2.5-6 4 12 2.5-6h4"/>'),
  chev: '<svg class="chev" viewBox="0 0 24 24" fill="none" stroke-width="2" stroke-linecap="round"><path d="M6 9l6 6 6-6"/></svg>',
  ext: '<svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
  inbox: I('<path d="M3.5 13.5l2.5-8h12l2.5 8v5a1 1 0 0 1-1 1h-15a1 1 0 0 1-1-1v-5z"/><path d="M3.5 13.5h5l1.5 2.5h4l1.5-2.5h5"/>'),
  link: '<svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></svg>',
};

export const SEVERITY = { critical: "Critical", high: "High", elevated: "Elevated", medium: "Medium",
  low: "Low", normal: "Normal", anomaly: "Anomaly", watch: "Watch", rule: "Rule", test: "Test" };
export const COLORS = { critical: "var(--neg)", high: "var(--neg)", elevated: "var(--warn)", medium: "var(--warn)",
  low: "var(--pos)", normal: "var(--pos)" };

export const tag = (kind, text) => `<span class="tag ${esc(kind)}">${esc(text ?? SEVERITY[kind] ?? kind)}</span>`;
export const chip = (text) => `<span class="chip">${esc(text)}</span>`;

export function spark(values, color) {
  const v = (values || []).filter(isNum);
  if (v.length < 2) return '<svg class="spark"></svg>';
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const pts = v.map((y, i) => `${(i / (v.length - 1)) * 100},${24 - ((y - lo) / span) * 22 + 1}`).join(" ");
  return `<svg class="spark" viewBox="0 0 100 26" preserveAspectRatio="none">
    <polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.3" vector-effect="non-scaling-stroke"/></svg>`;
}

export function scorebar(score, threshold) {
  if (!isNum(score)) return '<span class="muted">rule</span>';
  const lo = 0.3, hi = Math.max(0.85, (threshold || 0.8) + 0.05);
  const w = Math.max(0, Math.min(1, (score - lo) / (hi - lo))) * 100;
  const t = threshold ? ((threshold - lo) / (hi - lo)) * 100 : null;
  const color = threshold && score >= threshold ? "var(--neg)" : threshold && score >= 0.9 * threshold ? "var(--warn)" : "var(--accent)";
  return `<span class="scorebar"><span class="b"><i style="width:${w}%;background:${color}"></i>${t ? `<u style="left:${t}%"></u>` : ""}</span>${fmt.n(score)}</span>`;
}

export function confidence(level) {
  const n = { low: 1, medium: 2, high: 3 }[level] || 0;
  return `<span class="conf" title="Explanation confidence: ${esc(level || "unknown")}">${[1, 2, 3].map((i) => `<i class="${i <= n ? "on" : ""}"></i>`).join("")}</span>`;
}

export const empty = (title, text) =>
  `<div class="empty">${icons.inbox}<b>${esc(title)}</b><div>${esc(text || "")}</div></div>`;

export const skeleton = (h = 120) => `<div class="skel" style="height:${h}px"></div>`;

export const panel = ({ title, sub = "", right = "", body = "", cls = "", flush = false, id = "" }) =>
  `<section class="panel ${cls}" ${id ? `id="${id}"` : ""}>
    ${title ? `<div class="panel-h"><h2>${esc(title)}</h2><span class="sub">${esc(sub)}</span><div class="right">${right}</div></div>` : ""}
    <div class="panel-b ${flush ? "flush" : ""}">${body}</div></section>`;

export const figure = (label, value, sub = "", cls = "") =>
  `<div><div class="label">${esc(label)}</div><div class="fig ${cls}">${value}</div><div class="fig-sub">${sub}</div></div>`;
