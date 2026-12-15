"""Live search: when you search, ask Bazaraki, Marketplace and Telegram for those filters right now.

Results are stored like any other listing, so the app shows stored results at once and live ones as each
platform answers. A search for the same filters within a few minutes reuses the previous answer.
"""

import asyncio
import json
import logging
import secrets
import time
from typing import Any, Optional

from . import scrape, vocab
from .config import config
from .db import DB
from .monid import BudgetExceeded, Monid
from .sources import bazaraki, browser, facebook, fb_marketplace, telegram
from .sources.base import Context

log = logging.getLogger("autocy")

CACHE_SECONDS = 600
SOURCE_TIMEOUT = 120
LONG_TIMEOUT = 300  # a first full read of a make is up to 30-40 pages
FULL_EVERY = 7 * 86400
FULL_PAGES = 40
BAZARAKI_FULL_PAGES = 50  # 3,000 ads of one make, ~$0.12
LIVE_SOURCES = ("bazaraki", "fb_marketplace", "telegram")

JOBS: dict[str, dict[str, Any]] = {}
_recent: dict[str, tuple[float, str]] = {}


def _int(v: Any) -> Optional[int]:
    try:
        return int(float(v)) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _key(f: dict[str, Any]) -> str:
    keep = {k: f.get(k) for k in ("make", "model", "district", "price_min", "price_max", "q")}
    return json.dumps(keep, sort_keys=True, default=str)


def plan(f: dict[str, Any], sources_off: list[str]) -> dict[str, dict[str, Any]]:
    """Which platforms to ask, and what to ask each of them, for these filters."""
    makes = list(f.get("make") or [])[:3]
    models = list(f.get("model") or [])
    q = (f.get("q") or "").strip()
    districts = list(f.get("district") or [])
    price = (_int(f.get("price_min")), _int(f.get("price_max")))
    wanted = set(f.get("source") or LIVE_SOURCES)
    out: dict[str, dict[str, Any]] = {}
    if "bazaraki" in wanted:
        district = districts[0] if len(districts) == 1 and not makes else None
        out["bazaraki"] = {"searches": [{"make": m, "district": None, "price_min": price[0], "price_max": price[1],
                                         "q": q} for m in makes]
                           or [{"make": None, "district": district, "price_min": price[0], "price_max": price[1],
                                "q": q}],
                           "pages": 2 if len(makes) <= 1 else 1}
    if "fb_marketplace" in wanted:
        model = models[0] if len(makes) == 1 and len(models) == 1 else ""
        queries = [(f"{vocab.search_name(m)} {model} {q}".strip(), m) for m in makes] or [(q, None)]
        # Through the spare Facebook account, keep it to a page or two per search.
        pages = 1 if facebook.logged_in() else max(2, 4 // len(queries))
        out["fb_marketplace"] = {"queries": queries[:2] if facebook.logged_in() else queries, "band": price,
                                 "pages": pages}
    terms = telegram.search_terms(makes, q)
    if "telegram" in wanted and terms:
        out["telegram"] = {"terms": terms}
    return {k: v for k, v in out.items() if k not in sources_off}


async def _bazaraki(ctx: Context, p: dict[str, Any]) -> list:
    # Sold/deleted Bazaraki ads are marked by the weekly full sweep: promoted ads and rough posting times make
    # "missing from the newest pages" unreliable.
    # Until the weekly sweep has run, the first search for a make reads all of its pages (60 ads each, up to
    # BAZARAKI_FULL_PAGES); after that, only the newest pages.
    swept = time.time() - (ctx.db.get("sweep:bazaraki") or 0) < FULL_EVERY
    out = []
    for s in p["searches"]:
        key = f"bzk_full:{(s.get('make') or '').lower()}"
        full = bool(s.get("make")) and not swept and time.time() - (ctx.db.get(key) or 0) > FULL_EVERY
        listings, _ = await bazaraki.search(ctx, config.bazaraki_browser, BAZARAKI_FULL_PAGES if full else p["pages"],
                                            config.concurrency, **s)
        if full and listings:
            ctx.db.set(key, int(time.time()))
        out += listings
    return out


async def _marketplace(ctx: Context, p: dict[str, Any]) -> list:
    out = []
    for query, make in p["queries"]:
        # The first search for a make reads every page of it (price slices of ~24); for a week after that, a
        # search only reads what's new since the previous one, since the rest is already stored.
        key = f"fbm_full:{query.lower()}:{p['band'][0]}-{p['band'][1]}"
        # Full reads go through Monid even with the Facebook account: 40 pages in a row would get it locked.
        full = bool(query) and time.time() - (ctx.db.get(key) or 0) > FULL_EVERY
        listings, complete = await fb_marketplace.scrape(
            ctx, config.marketplace_center, config.marketplace_radius_km, FULL_PAGES if full else p["pages"],
            sweep=full, concurrency=config.concurrency, use_browser=config.marketplace_browser, query=query,
            band=p["band"], use_account=not full)
        if full and listings:
            ctx.db.set(key, int(time.time()))
        if not listings and not complete:
            raise RuntimeError("no Marketplace page could be loaded (see the notes)")
        if make and len(listings) >= 5:
            share = sum(l.make == make for l in listings) / len(listings)
            if share < 0.5:
                ctx.note(f"Marketplace: only {share:.0%} of results for '{query}' were {make}s "
                         "(Facebook may be ignoring the search words)")
        out += listings
    return out


async def _run(db: DB, job_id: str, f: dict[str, Any]) -> None:
    job = JOBS[job_id]
    monid = Monid(scrape.run_budget(db))
    ctx = Context(db=db, monid=monid)

    async def one(name: str, p: dict[str, Any]) -> None:
        state = job["sources"][name]
        try:
            if name == "bazaraki":
                coro = _bazaraki(ctx, p)
            elif name == "fb_marketplace":
                coro = _marketplace(ctx, p)
            else:
                coro = telegram.search(ctx, p["terms"])
            listings = await asyncio.wait_for(coro, LONG_TIMEOUT if name in ("fb_marketplace", "bazaraki")
                                              else SOURCE_TIMEOUT)
            state.update(found=0, new=0, sold=0)
            for l in {l.source_id: l for l in listings}.values():
                result = db.upsert(l)
                state["found"] += 1
                state["new"] += result == "new"
                state["sold"] += l.status == "sold"
            state["state"] = "done"
        except asyncio.TimeoutError:
            state.update(state="error", error="took too long")
        except BudgetExceeded:
            state.update(state="error", error="monthly limit reached (free browser blocked)")
        except Exception as e:
            log.exception("live %s failed", name)
            state.update(state="error", error=str(e)[:200])

    try:
        async with browser.session(), facebook.session():
            await asyncio.gather(*[one(name, p) for name, p in job["plan"].items()])
    finally:
        await monid.close()
        job.update(done=True, cost_usd=round(monid.spent, 4), notes=ctx.notes[-10:])
        if monid.spent:
            run_id = db.start_run("live")
            db.finish_run(run_id, "ok", {"sources": job["sources"], "filters": f}, monid.spent)


def start(db: DB, f: dict[str, Any]) -> str:
    """Start a live search for these filters (or reuse a recent one) and return its id."""
    now = time.time()
    for jid in [j for j, job in JOBS.items() if now - job["started"] > 3600]:
        JOBS.pop(jid, None)
    key = _key(f)
    hit = _recent.get(key)
    if hit and now - hit[0] < CACHE_SECONDS and hit[1] in JOBS:
        return hit[1]
    job_id = secrets.token_hex(6)
    p = plan(f, scrape.settings(db)["sources_off"])
    JOBS[job_id] = {"started": now, "done": not p, "plan": p,
                    "sources": {name: {"state": "running"} for name in p}}
    _recent[key] = (now, job_id)
    if p:
        asyncio.get_running_loop().create_task(_run(db, job_id, f))
    return job_id


def status(job_id: str) -> Optional[dict[str, Any]]:
    job = JOBS.get(job_id)
    if job is None:
        return None
    return {"id": job_id, "done": job["done"], "sources": job["sources"], "cost_usd": job.get("cost_usd", 0),
            "notes": job.get("notes", [])}


def cached(f: dict[str, Any]) -> bool:
    """True when a search for these filters ran in the last few minutes (starting it again costs nothing)."""
    hit = _recent.get(_key(f))
    return bool(hit and time.time() - hit[0] < CACHE_SECONDS and hit[1] in JOBS)


def recent(n: int = 10) -> list[dict[str, Any]]:
    """The latest live searches, newest first, for the diagnostics page."""
    from .diag import scrub

    keys = {jid: key for key, (_, jid) in _recent.items()}
    out = []
    for jid, job in sorted(JOBS.items(), key=lambda kv: kv[1]["started"], reverse=True)[:n]:
        st = status(jid) or {}
        st["filters"] = json.loads(keys.get(jid, "{}"))
        st["started"] = time.strftime("%m-%d %H:%M:%S", time.gmtime(job["started"]))
        out.append(json.loads(scrub(json.dumps(st, default=str, ensure_ascii=False))))
    return out
