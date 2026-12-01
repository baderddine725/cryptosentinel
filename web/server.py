"""CryptoSentinel web app: a read-only JSON API over the serving layer + the static front end.

Run:  uvicorn web.server:app --host 0.0.0.0 --port 8501      (docker compose service "dashboard")
API:  GET /api/summary /api/market /api/alerts /api/news /api/models /api/health
      POST /api/subscribe (e-mail alerts, double opt-in via SNS, see web/subscribe.py)
"""
import logging
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from common.config import SYMBOLS
from web import data

log = logging.getLogger("web")
STATIC = Path(__file__).parent / "static"
app = FastAPI(title="CryptoSentinel", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def window(hours: int) -> int:
    if hours not in data.WINDOWS:
        raise HTTPException(400, f"hours must be one of {data.WINDOWS}")
    return hours


def run(fn, *args):
    """Backend errors -> 503 with a short message (the UI shows a connectivity state)."""
    try:
        return JSONResponse({**fn(*args), "served_at": int(time.time() * 1000)})
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("api %s failed", fn.__name__)
        raise HTTPException(503, f"backend unavailable: {type(e).__name__}")


@app.get("/api/summary")
def summary(hours: int = Query(6)):
    return run(data.summary, window(hours))


@app.get("/api/market")
def market(symbol: str = Query(SYMBOLS[0]), hours: int = Query(6)):
    if symbol not in SYMBOLS:
        raise HTTPException(400, "unknown symbol")
    return run(data.market, symbol, window(hours))


@app.get("/api/alerts")
def alerts():
    return run(data.alerts)


@app.get("/api/news")
def news():
    return run(data.news)


@app.get("/api/models")
def models():
    return run(data.models)


@app.get("/api/health")
def health(hours: int = Query(6)):
    return run(data.health, window(hours))


@app.post("/api/subscribe")
async def subscribe(request: Request):
    from web import subscribe as sub
    if int(request.headers.get("content-length") or 0) > 4096:
        raise HTTPException(413, "request too large")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "invalid JSON")
    # behind no proxy: the socket peer is the visitor
    client = request.client.host if request.client else "unknown"
    try:
        return sub.subscribe(body, client)
    except sub.SubscribeError as e:
        raise HTTPException(e.status, str(e))


@app.get("/api/config")
def config():
    return {"symbols": SYMBOLS, "windows": list(data.WINDOWS)}


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
