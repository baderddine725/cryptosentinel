"""The front end escapes every string from the API (the page is public). Runs ui.js in Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[1] / "web" / "static" / "js" / "ui.js"

SCRIPT = """
const ui = await import(process.argv[2]);
const out = {
  esc: ui.esc('<img src=x onerror="alert(1)">'),
  js: ui.safeUrl("javascript:alert(1)"),
  ok: ui.safeUrl("https://x.y/a?b=1&c=2"),
  tag: ui.tag("high", "<b>"),
  chip: ui.chip("<script>"),
  price: ui.fmt.price(85487.14), pct: ui.fmt.pct(-2.0849), sigma: ui.fmt.sigma(12.04),
};
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_ui_escapes_and_formats(tmp_path):
    script = tmp_path / "t.mjs"
    script.write_text(SCRIPT)
    res = subprocess.run(["node", str(script), UI.as_uri()], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert "<" not in out["esc"] and "&lt;img" in out["esc"] and "&quot;" in out["esc"]
    assert out["js"] is None and out["ok"] == "https://x.y/a?b=1&amp;c=2"
    assert "<b>" not in out["tag"] and "<script>" not in out["chip"]
    assert out["price"] == "85,487.14" and out["pct"] == "-2.08%" and out["sigma"] == "+12.0σ"
