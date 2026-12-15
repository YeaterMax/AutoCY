"""HTTP API + scheduler. Serves the built PWA from ../frontend/dist."""

import asyncio
import hashlib
import hmac
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import diag, discovery, live, scrape
from .sources import facebook, instagram, telegram
from .config import config
from .db import DB
from .monid import Monid, api_key, save_key

log = logging.getLogger("autocy")
CY = ZoneInfo("Asia/Nicosia")
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
COOKIE = "autocy_session"

config.data_dir.mkdir(parents=True, exist_ok=True)
diag.install()
db = DB(config.db_path)
discovery.seed(db)


def _token() -> str:
    return hmac.new(config.secret.encode(), config.app_password.encode(), hashlib.sha256).hexdigest()


def auth(request: Request) -> None:
    if not config.app_password:
        return
    if not hmac.compare_digest(request.cookies.get(COOKIE, ""), _token()):
        raise HTTPException(401, "login required")


def authed(request: Request) -> bool:
    try:
        auth(request)
        return True
    except HTTPException:
        return False


# Browsing and searching are open to anyone with the link (so problems can be checked without the password);
# anything that changes the app, its accounts or keys, or starts a full sweep still needs the password.
GUEST_SEARCH_GAP = 15
_guest_last = 0.0


def schedule() -> dict[str, Any]:
    return db.get("schedule", {"times": config.schedule, "days": [0, 1, 2, 3, 4, 5, 6], "enabled": True})


async def _scheduler() -> None:
    """Fire scheduled runs at the configured Cyprus-local times."""
    fired: set[str] = set()
    while True:
        try:
            s = schedule()
            now = datetime.now(CY)
            key = now.strftime("%Y-%m-%d %H:%M")
            if s.get("enabled") and now.weekday() in s.get("days", []) and now.strftime("%H:%M") in s.get("times", []) \
                    and key not in fired:
                fired.add(key)
                asyncio.create_task(scrape.run(db, "schedule"))
        except Exception:
            log.exception("scheduler")
        await asyncio.sleep(20)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_scheduler())
    yield
    task.cancel()


app = FastAPI(title="AutoCY", lifespan=lifespan)


class Login(BaseModel):
    password: str


@app.post("/api/login")
def login(body: Login, response: Response):
    if config.app_password and not hmac.compare_digest(body.password, config.app_password):
        time.sleep(1)
        raise HTTPException(401, "wrong password")
    response.set_cookie(COOKIE, _token(), max_age=365 * 86400, httponly=True, samesite="lax", secure=True)
    return {"ok": True}


@app.get("/api/me")
def me(_: None = Depends(auth)):
    return {"ok": True}


def _multi(v: Optional[str]) -> list[str]:
    return [x for x in (v or "").split(",") if x]


def _filters(request: Request) -> dict[str, Any]:
    p = request.query_params
    f: dict[str, Any] = {k: _multi(p.get(k)) for k in
                         ["make", "model", "fuel", "gearbox", "body", "color", "drivetrain", "district", "source"]}
    for k in ["year", "price", "km", "engine"]:
        for b in ["min", "max"]:
            if p.get(f"{k}_{b}"):
                f[f"{k}_{b}"] = float(p[f"{k}_{b}"])
    f.update(q=p.get("q"), sort=p.get("sort"), limit=p.get("limit"), offset=p.get("offset"),
             include_unknown=p.get("include_unknown", "1") == "1")
    return f


@app.get("/api/listings")
def listings(request: Request):
    return db.search(_filters(request))


@app.post("/api/live")
async def live_start(request: Request):
    """Ask the platforms for these filters now; poll /api/live/{id} and reload listings as sources finish."""
    global _guest_last
    f = _filters(request)
    if not authed(request) and not live.cached(f):
        if time.time() - _guest_last < GUEST_SEARCH_GAP:
            raise HTTPException(429, "one search every few seconds without the password")
        _guest_last = time.time()
    return live.status(live.start(db, f))


@app.get("/api/live/{job_id}")
def live_status(job_id: str):
    st = live.status(job_id)
    if st is None:
        raise HTTPException(404)
    return st


@app.get("/api/listings/{listing_id}")
def listing(listing_id: int):
    item = db.listing(listing_id)
    if not item:
        raise HTTPException(404)
    return item


class SaveBody(BaseModel):
    saved: bool


@app.post("/api/listings/{listing_id}/save")
def save(listing_id: int, body: SaveBody, _: None = Depends(auth)):
    db.save(listing_id, body.saved)
    return {"saved": body.saved}


@app.get("/api/saved")
def saved(_: None = Depends(auth)):
    return {"items": db.saved_listings()}


@app.get("/api/facets")
def facets():
    return db.facets()


@app.get("/api/status")
async def status(request: Request):
    balance = None
    m = Monid()
    try:
        balance = await m.balance()
    except Exception as e:
        log.info("balance: %s", e)
    finally:
        await m.close()
    return {"running": scrape.is_running(), "runs": db.runs(10), "monid_balance": balance,
            "month_cost": scrape.month_spent(db), "schedule": schedule(), "channels": db.channels(enabled_only=False),
            "telegram_account": telegram.account_ready(), "facebook_account": facebook.logged_in(), "instagram_account": instagram.logged_in(),
            "monid_key": bool(api_key()), "version": _read(config.data_dir / "version").strip(),
            "update_log": _update_log(),
            "sources": config.sources,
            "settings": scrape.settings(db)}


def _update_log() -> str:
    lines = [ln for ln in _read(config.data_dir / "update.log").splitlines() if "password" not in ln.lower()]
    return "\n".join(lines[-6:])


@app.get("/api/diag")
def diagnostics(lines: int = 150):
    """What the server has been doing: recent searches per source and the latest log lines (no secrets)."""
    return {"version": _read(config.data_dir / "version").strip(), "running": scrape.is_running(),
            "telegram_account": telegram.account_ready(), "facebook_account": facebook.logged_in(), "instagram_account": instagram.logged_in(),
            "monid_key": bool(api_key()), "month_cost": scrape.month_spent(db), "settings": scrape.settings(db),
            "runs": db.runs(5), "live": live.recent(10), "log": list(diag.LINES)[-max(1, min(lines, 400)):]}


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


@app.post("/api/update")
def update(_: None = Depends(auth)):
    """Ask the server to update itself from GitHub (a root service watches this file and re-runs the installer)."""
    (config.data_dir / "update-request").write_text(str(int(time.time())))
    return {"ok": True}


@app.post("/api/refresh")
async def refresh(request: Request, source: Optional[str] = None):
    """Run now. Without the password only the free account sources, once every 10 minutes (for checking them)."""
    global _guest_run
    if not authed(request):
        free = {"instagram": instagram.logged_in(), "fb_groups": facebook.logged_in()}
        if not free.get(source or ""):
            raise HTTPException(401, "login required")
        if time.time() - _guest_run < 600:
            raise HTTPException(429, "one check every 10 minutes")
        _guest_run = time.time()
    if scrape.is_running():
        return {"started": False, "reason": "already running"}
    asyncio.create_task(scrape.run(db, "manual", [source] if source else None))
    return {"started": True}


_guest_run = 0.0


class Schedule(BaseModel):
    times: list[str]
    days: list[int]
    enabled: bool


@app.put("/api/schedule")
def set_schedule(body: Schedule, _: None = Depends(auth)):
    times = sorted({t for t in body.times if len(t) == 5 and t[2] == ":"})[:5]  # at most 5 runs a day
    db.set("schedule", {"times": times, "days": sorted(set(body.days)), "enabled": body.enabled})
    return schedule()


class MonidKey(BaseModel):
    key: str


@app.put("/api/monid")
async def set_monid_key(body: MonidKey, _: None = Depends(auth)):
    save_key(body.key)
    m = Monid()
    try:
        return {"ok": True, "balance": await m.balance()}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}
    finally:
        await m.close()


class Settings(BaseModel):
    monthly_budget: Optional[float] = None
    sources_off: list[str]


@app.put("/api/settings")
def set_settings(body: Settings, _: None = Depends(auth)):
    budget = None if body.monthly_budget is None else max(0.0, body.monthly_budget)
    db.set("settings", {"monthly_budget": budget, "sources_off": [s for s in body.sources_off if s in config.sources]})
    return scrape.settings(db)


# --- connecting the Telegram and Facebook accounts from the app ------------------------------------------------

_logins: dict[str, Any] = {}


class LoginStep(BaseModel):
    step: str  # "start", "code", "password", "check", "cancel"
    phone: str = ""
    api_id: str = ""
    api_hash: str = ""
    email: str = ""
    password: str = ""
    code: str = ""
    cookies: str = ""


async def _login_step(platform: str, body: LoginStep) -> dict[str, str]:
    for name, stale in list(_logins.items()):  # a login left half-way keeps a browser open: drop it after 10 min
        if time.time() - stale.started > 600:
            await stale.close()
            _logins.pop(name, None)
    cur = _logins.get(platform)
    if body.step == "cookies" and platform == "facebook":
        if cur:
            await cur.close()
            _logins.pop(platform, None)
        result = await facebook.import_cookies(body.cookies)
        if result["state"] == "ok":
            _source_on("fb_groups")
        return result
    if platform == "instagram":
        result = await instagram.import_cookies(body.cookies)
        if result["state"] == "ok":
            _source_on("instagram")
        return result
    if body.step == "cancel" or (body.step == "start" and cur):
        if cur:
            await cur.close()
        _logins.pop(platform, None)
        if body.step == "cancel":
            return {"state": "cancelled"}
    if body.step == "start":
        cur = _logins[platform] = telegram.Login() if platform == "telegram" else facebook.Login()
        result = await (cur.start(body.phone, body.api_id, body.api_hash) if platform == "telegram"
                        else cur.start(body.email, body.password))
    elif cur is None:
        return {"state": "error", "message": "Start again."}
    elif body.step == "code":
        result = await cur.code(body.code)
    elif body.step == "password" and platform == "telegram":
        result = await cur.password(body.password)
    else:
        result = await cur.check()
    if result["state"] in ("ok", "error", "keys", "puzzle"):
        await cur.close()
        _logins.pop(platform, None)
    if result["state"] == "ok" and platform == "facebook":
        _source_on("fb_groups")
    return result


def _source_on(name: str) -> None:
    """Facebook groups and Instagram were off because they were paid; with an account they're free."""
    st = db.get("settings")
    if st:
        db.set("settings", {**st, "sources_off": [x for x in st.get("sources_off", []) if x != name]})


@app.post("/api/accounts/{platform}")
async def account_login(platform: str, body: LoginStep, _: None = Depends(auth)):
    if platform not in ("telegram", "facebook", "instagram"):
        raise HTTPException(404)
    try:
        return await _login_step(platform, body)
    except Exception as e:
        log.exception("%s login", platform)
        cur = _logins.pop(platform, None)
        if cur:
            await cur.close()
        return {"state": "error", "message": str(e)[:300]}


@app.delete("/api/accounts/{platform}")
async def account_logout(platform: str, _: None = Depends(auth)):
    if platform == "facebook":
        facebook.state_path().unlink(missing_ok=True)
    elif platform == "instagram":
        instagram.state_path().unlink(missing_ok=True)
    elif platform == "telegram":
        await telegram.disconnect()
        config.telegram_session.unlink(missing_ok=True)
    return {"ok": True}


class ChannelBody(BaseModel):
    platform: str
    handle: str
    enabled: Optional[bool] = None


@app.post("/api/channels")
def add_channel(body: ChannelBody, _: None = Depends(auth)):
    handle = body.handle.strip()
    if body.platform == "telegram":
        handle = handle.split("t.me/")[-1].strip("/@ ").removeprefix("s/")
    kind = "hashtag" if body.platform == "instagram" and handle.startswith("#") else ""
    if body.platform == "website" and not handle.startswith("http"):
        handle = "https://" + handle
    db.add_channel(body.platform, handle.lstrip("#@"), handle, kind)
    return {"ok": True}


@app.patch("/api/channels")
def toggle_channel(body: ChannelBody, _: None = Depends(auth)):
    if body.enabled is not None:
        db.update_channel(body.platform, body.handle, enabled=int(body.enabled))
    return {"ok": True}


media = config.data_dir / "media"
media.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=media), name="media")

if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        file = DIST / path
        if path and file.is_file() and DIST in file.resolve().parents:
            return FileResponse(file)
        return FileResponse(DIST / "index.html")
