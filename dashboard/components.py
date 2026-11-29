"""Small HTML building blocks for the dashboard. Every external string (LLM text, news titles,
URLs) is escaped here: the page is public, nothing from a feed may inject markup."""
from html import escape

from dashboard.theme import ACCENT, FAINT, MUTED, NEG, POS, SEVERITY, WARN

LOGO = (f'<svg width="30" height="30" viewBox="0 0 32 32" fill="none" aria-hidden="true">'
        f'<rect x="1" y="1" width="30" height="30" rx="8" stroke="#1E2633" fill="#0F141C"/>'
        f'<path d="M7 20 L12 14 L16 17 L21 9 L25 13" stroke="{ACCENT}" stroke-width="2" fill="none" '
        f'stroke-linecap="round" stroke-linejoin="round"/>'
        f'<circle cx="21" cy="9" r="2.2" fill="{NEG}"/></svg>')


def e(x) -> str:
    return escape("" if x is None else str(x))


def safe_url(u) -> str | None:
    u = str(u or "").strip()
    return escape(u, quote=True) if u.startswith(("https://", "http://")) else None


def fmt_pct(x, digits=2, signed=True) -> str:
    if x is None or x != x:
        return "—"
    return f"{x:+.{digits}f}%" if signed else f"{x:.{digits}f}%"


def tone(x) -> str:
    return "" if x is None or x != x or x == 0 else ("pos" if x > 0 else "neg")


def header(status: str, status_color: str, data_time: str, detector: str) -> str:
    return f"""
<div class="cs-header">
  <div class="cs-brand">{LOGO}
    <div><div class="name">CryptoSentinel</div>
    <div class="tag">AI-powered cryptocurrency risk intelligence</div></div>
  </div>
  <div class="cs-status">
    <span class="cs-pill"><span class="cs-dot live" style="background:{status_color}"></span>{e(status)}</span>
    <span>Data as of <b>{e(data_time)}</b></span>
    <span>Detector <b>{e(detector)}</b></span>
  </div>
</div>"""


def severity(level: str) -> str:
    label, color = SEVERITY.get(str(level).lower(), (str(level).title(), MUTED))
    return (f'<span class="cs-sev" style="color:{color};background:{color}1A;border:1px solid {color}40">'
            f'<span class="cs-dot" style="background:{color}"></span>{e(label)}</span>')


def risk_hero(level: str, reasons: list[str], rule: str) -> str:
    label, color = SEVERITY.get(level, (level.title(), MUTED))
    items = "".join(f"<li>{e(r)}</li>" for r in reasons[:4])
    return f"""
<div class="cs-card cs-hero"><div class="bar" style="background:{color}"></div>
  <div class="label">Overall market risk</div>
  <div class="level" style="color:{color}">{e(label)}</div>
  <ul>{items}</ul>
  <div class="rule">{e(rule)}</div>
</div>"""


def kpi(label: str, value: str, sub: str = "", value_class: str = "") -> str:
    return (f'<div class="cs-card cs-kpi"><div class="label">{e(label)}</div>'
            f'<div class="value {value_class}">{e(value)}</div><div class="sub">{e(sub)}</div></div>')


def kpi_grid(cards: list[str]) -> str:
    return f'<div class="cs-grid">{"".join(cards)}</div>'


def section(title: str, subtitle: str = "") -> str:
    return f'<div class="cs-section"><div class="t">{e(title)}</div><div class="s">{e(subtitle)}</div></div>'


def chip(text: str) -> str:
    return f'<span class="cs-chip">{e(text)}</span>'


def alert_card(a: dict, ctx: dict) -> str:
    test = chip("TEST") if a.get("test") else ""
    score = ctx.get("anomaly_score")
    fv = ctx.get("forecast_vol_60m_pct")
    facts = [("Move 1 min", f'<span class="{tone(ctx.get("move_1m_pct"))}">{fmt_pct(ctx.get("move_1m_pct"))}</span>'),
             ("Move 15 min", f'<span class="{tone(ctx.get("move_15m_pct"))}">{fmt_pct(ctx.get("move_15m_pct"))}</span>'),
             ("Size of move", f'{ctx.get("ret_z", 0):+.1f} σ' if ctx.get("ret_z") is not None else "—"),
             ("Anomaly score", f"{score:.3f}" if score is not None else "rule"),
             ("Vol forecast 60 min", fmt_pct(fv, signed=False) if fv is not None else "—"),
             ("Confidence", e(a.get("confidence") or "—")),
             ("Latency", f'{a.get("latency_s")} s' if a.get("latency_s") is not None else "—")]
    facts_html = "".join(f"<div>{e(k)}<b>{v}</b></div>" for k, v in facts)
    return f"""
<div class="cs-alert-head">{severity(a.get('risk', 'low'))}
  <span class="asset">{e(a.get('symbol'))}</span>{chip(str(a.get('cause', '')).replace('-', ' '))}{test}
  <span class="time mono">{e(a.get('minute_utc'))} UTC</span></div>
<div class="cs-alert-sum">{e(a.get('summary'))}</div>
<div class="cs-facts">{facts_html}</div>"""


def news_item(n: dict, when: str) -> str:
    url = safe_url(n.get("url"))
    title = e(n.get("title") or "(untitled)")
    head = f'<a href="{url}" target="_blank" rel="noopener noreferrer">{title}</a>' if url else f"<span>{title}</span>"
    coin = str(n.get("coin") or "MARKET").replace("USDT", "")
    return (f'<div class="cs-news">{head}<div class="meta">{chip(coin)}<span>{e(n.get("source"))}</span>'
            f'<span>·</span><span>{e(when)}</span></div></div>')


def link_list(urls: list) -> str:
    links = [f'<a href="{u}" target="_blank" rel="noopener noreferrer">[{i + 1}]</a>'
             for i, u in enumerate(filter(None, (safe_url(x) for x in urls)))]
    return " ".join(links)


def status_color(level: str) -> str:
    return {"Live": POS, "Delayed": WARN, "Offline": NEG}.get(level, FAINT)
