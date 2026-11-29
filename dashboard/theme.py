"""Design tokens, page CSS and the Altair chart theme. One place for every color and size."""
# ---------------------------------------------------------------- tokens
BG = "#0A0D13"          # page
SURFACE = "#0F141C"     # cards
SURFACE_2 = "#141A24"   # raised / hover
BORDER = "#1E2633"
GRID = "#161D28"
TEXT = "#E6EAF0"
MUTED = "#8A94A6"
FAINT = "#566074"
ACCENT = "#38BDF8"      # interactive / model series
ACCENT_2 = "#818CF8"    # secondary series
POS = "#10B981"
NEG = "#EF4444"
WARN = "#F59E0B"

SEVERITY = {  # label, color
    "critical": ("Critical", NEG), "high": ("High", NEG), "medium": ("Medium", WARN),
    "elevated": ("Elevated", WARN), "low": ("Low", POS), "normal": ("Normal", POS),
}

FONT = "Inter, ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif"
MONO = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace"

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

html, body, [class*="css"], .stApp {{ font-family: {FONT}; }}
.stApp {{ background: {BG}; }}
[data-testid="stHeader"] {{ background: transparent; height: 0; }}
#MainMenu, footer {{ visibility: hidden; }}
.block-container {{ padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1480px; }}
h1, h2, h3, h4 {{ letter-spacing: -0.01em; }}
hr {{ border-color: {BORDER}; }}

/* ---- header ---- */
.cs-header {{ display: flex; align-items: center; justify-content: space-between; gap: 16px;
  flex-wrap: wrap; padding: 4px 0 18px; border-bottom: 1px solid {BORDER}; margin-bottom: 18px; }}
.cs-brand {{ display: flex; align-items: center; gap: 12px; }}
.cs-brand .name {{ font-size: 18px; font-weight: 600; color: {TEXT}; }}
.cs-brand .tag {{ font-size: 12.5px; color: {MUTED}; margin-top: 1px; }}
.cs-status {{ display: flex; align-items: center; gap: 18px; flex-wrap: wrap; font-size: 12.5px; color: {MUTED}; }}
.cs-status b {{ color: {TEXT}; font-weight: 500; font-family: {MONO}; }}
.cs-pill {{ display: inline-flex; align-items: center; gap: 7px; padding: 3px 10px; border-radius: 999px;
  border: 1px solid {BORDER}; background: {SURFACE}; font-size: 12px; color: {TEXT}; white-space: nowrap; }}
.cs-dot {{ width: 7px; height: 7px; border-radius: 50%; display: inline-block; }}
.cs-dot.live {{ box-shadow: 0 0 0 3px rgba(16,185,129,.15); }}

/* ---- cards / KPIs ---- */
.cs-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; }}
.cs-card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; padding: 14px 16px; }}
.cs-kpi .label {{ font-size: 11.5px; color: {MUTED}; text-transform: uppercase; letter-spacing: .06em; }}
.cs-kpi .value {{ font-size: 22px; font-weight: 600; color: {TEXT}; margin-top: 6px;
  font-variant-numeric: tabular-nums; }}
.cs-kpi .sub {{ font-size: 12px; color: {FAINT}; margin-top: 3px; }}
.cs-hero {{ position: relative; overflow: hidden; height: 100%; }}
.cs-hero .label {{ font-size: 11.5px; color: {MUTED}; text-transform: uppercase; letter-spacing: .08em; }}
.cs-hero .level {{ font-size: 34px; font-weight: 700; margin: 6px 0 8px; letter-spacing: -0.02em; }}
.cs-hero ul {{ margin: 0; padding-left: 16px; color: {MUTED}; font-size: 13px; line-height: 1.6; }}
.cs-hero .bar {{ position: absolute; left: 0; top: 0; bottom: 0; width: 3px; }}
.cs-hero .rule {{ font-size: 11.5px; color: {FAINT}; margin-top: 10px; }}

/* ---- sections ---- */
.cs-section {{ display: flex; align-items: baseline; justify-content: space-between; gap: 12px;
  margin: 26px 0 10px; flex-wrap: wrap; }}
.cs-section .t {{ font-size: 15px; font-weight: 600; color: {TEXT}; }}
.cs-section .s {{ font-size: 12.5px; color: {FAINT}; }}

/* ---- chips ---- */
.cs-chip {{ display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11.5px; font-weight: 500;
  border: 1px solid {BORDER}; color: {MUTED}; background: {SURFACE_2}; white-space: nowrap; }}
.cs-sev {{ display: inline-flex; align-items: center; gap: 6px; padding: 2px 9px; border-radius: 6px;
  font-size: 11.5px; font-weight: 600; letter-spacing: .03em; text-transform: uppercase; }}
.mono {{ font-family: {MONO}; font-variant-numeric: tabular-nums; }}
.pos {{ color: {POS}; }} .neg {{ color: {NEG}; }} .warn {{ color: {WARN}; }} .muted {{ color: {MUTED}; }}

/* ---- alerts ---- */
.cs-alert-head {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
.cs-alert-head .asset {{ font-weight: 600; color: {TEXT}; font-size: 14.5px; }}
.cs-alert-head .time {{ margin-left: auto; font-size: 12px; color: {FAINT}; }}
.cs-alert-sum {{ color: {TEXT}; font-size: 14px; line-height: 1.55; margin: 10px 0 12px; }}
.cs-facts {{ display: flex; gap: 22px; flex-wrap: wrap; font-size: 12px; color: {FAINT}; }}
.cs-facts b {{ display: block; color: {TEXT}; font-size: 13.5px; font-weight: 500; margin-top: 2px;
  font-family: {MONO}; font-variant-numeric: tabular-nums; }}

/* ---- news ---- */
.cs-news {{ padding: 12px 2px; border-bottom: 1px solid {BORDER}; }}
.cs-news:last-child {{ border-bottom: 0; }}
.cs-news a {{ color: {TEXT}; text-decoration: none; font-weight: 500; font-size: 14px; line-height: 1.45; }}
.cs-news a:hover {{ color: {ACCENT}; }}
.cs-news .meta {{ font-size: 12px; color: {FAINT}; margin-top: 4px; display: flex; gap: 10px; flex-wrap: wrap;
  align-items: center; }}

/* ---- streamlit widgets, lightly ---- */
[data-testid="stVerticalBlockBorderWrapper"] {{ border-color: {BORDER} !important; border-radius: 10px; }}
[data-testid="stExpander"] details {{ border-color: {BORDER}; border-radius: 8px; background: {BG}; }}
[data-testid="stExpander"] summary {{ font-size: 13px; color: {MUTED}; }}
[data-testid="stDataFrame"] {{ border: 1px solid {BORDER}; border-radius: 10px; }}
.stCaption, [data-testid="stCaptionContainer"] {{ color: {FAINT} !important; }}
a {{ color: {ACCENT}; }}
@media (max-width: 640px) {{ .cs-hero .level {{ font-size: 28px; }} .cs-status {{ gap: 10px; }} }}
</style>
"""


# ---------------------------------------------------------------- Altair
def _altair_theme():
    axis = {"domainColor": BORDER, "gridColor": GRID, "tickColor": BORDER, "labelColor": MUTED,
            "titleColor": FAINT, "labelFont": FONT, "titleFont": FONT, "labelFontSize": 11,
            "titleFontSize": 11, "titleFontWeight": 500, "labelPadding": 6}
    return {"config": {
        "background": "transparent", "font": FONT,
        "view": {"stroke": None},
        "axis": axis, "axisX": {**axis, "grid": False, "labelAngle": 0},
        "axisY": {**axis, "domain": False, "ticks": False},
        "legend": {"labelColor": MUTED, "titleColor": FAINT, "labelFont": FONT, "orient": "top",
                   "labelFontSize": 11.5, "symbolType": "stroke", "title": None},
        "line": {"strokeWidth": 1.6},
        "range": {"category": [ACCENT, ACCENT_2, WARN, POS, NEG]},
        "title": {"color": TEXT, "font": FONT, "fontSize": 13, "fontWeight": 600, "anchor": "start"},
    }}


def register_altair():
    """Called once by the app (keeps this module importable without Altair, e.g. in tests)."""
    import altair as alt
    alt.themes.register("cryptosentinel", _altair_theme)
    alt.themes.enable("cryptosentinel")
