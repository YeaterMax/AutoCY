"""One scrape run: discover sources, fetch every enabled source, store, refresh saved listings."""

import asyncio
import logging
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from . import discovery
from .config import config
from .db import DB
from .models import Listing
from .monid import BudgetExceeded, Monid, MonidError
from .sources import bazaraki, browser, facebook, fb_marketplace, instagram, social, telegram, websites
from .sources.base import Context

log = logging.getLogger("autocy")
_lock = asyncio.Lock()


def is_running() -> bool:
    return _lock.locked()


SWEPT = ("bazaraki", "fb_marketplace")
# Marketplace pages per run when they are loaded as the spare Facebook account (keeps it looking like a person).
ACCOUNT_PAGES = 8
PAID_PAGES = 4
PAID = ("fb_groups", "instagram")
CY = ZoneInfo("Asia/Nicosia")


def settings(db: DB) -> dict[str, Any]:
    """Cost settings changed from the app: monthly Monid limit and which sources are switched off."""
    off = config.sources_off
    if facebook.logged_in():  # Facebook groups are free with the account
        off = [x for x in off if x != "fb_groups"]
    if instagram.logged_in():  # and Instagram with its account
        off = [x for x in off if x != "instagram"]
    return {"monthly_budget": config.monthly_budget, "sources_off": off, **db.get("settings", {})}


def month_spent(db: DB) -> float:
    start = datetime.now(CY).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    return db.query("SELECT COALESCE(SUM(cost_usd), 0) AS c FROM runs WHERE started_at >= ?", [start])[0]["c"]


def run_budget(db: DB) -> float | None:
    """What this run may spend: the rest of the monthly limit (and the per-run cap, if set)."""
    limits = [config.monid_budget] if config.monid_budget is not None else []
    monthly = settings(db).get("monthly_budget")
    if monthly is not None:
        limits.append(max(0.0, float(monthly) - month_spent(db)))
    return min(limits) if limits else None


def sweep_due(db: DB, source: str) -> bool:
    if source == "fb_marketplace" and facebook.logged_in():
        return False  # hundreds of page loads would get the spare Facebook account locked
    last = db.get(f"sweep:{source}", 0)
    tried = db.get(f"sweep_try:{source}", 0)
    now = time.time()
    days = config.sweep_days
    if source == "fb_marketplace" and not db.get("browser_ok:fb_marketplace", True):
        return False  # a full sweep through Monid costs ~$2-4: searches read each make fully instead
    # A failed sweep is retried after a day rather than on every run.
    return now - last > days * 86400 and now - tried > 86400


async def _source(ctx: Context, name: str, force_sweep: bool = False) -> list[Listing]:
    sweep = name in SWEPT and (force_sweep or sweep_due(ctx.db, name))
    if sweep:
        ctx.db.set(f"sweep_try:{name}", int(time.time()))
    started = int(time.time())
    if name == "bazaraki":
        if sweep:
            listings, complete = await bazaraki.sweep(ctx, config.bazaraki_browser, config.concurrency)
            ctx.sweeps[name] = (started, complete)
            return listings
        return await bazaraki.scrape(ctx, config.bazaraki_max_pages, config.bazaraki_browser)
    if name == "fb_marketplace":
        pages = config.marketplace_sweep_pages if sweep else config.marketplace_max_pages
        if facebook.logged_in():
            pages = min(pages, ACCOUNT_PAGES)
        elif not ctx.db.get("browser_ok:fb_marketplace", True):
            pages = min(pages, PAID_PAGES)  # bought from Monid: just the newest listings
        listings, complete = await fb_marketplace.scrape(ctx, config.marketplace_center, config.marketplace_radius_km,
                                                         pages, sweep=sweep, concurrency=config.concurrency,
                                                         use_browser=config.marketplace_browser)
        if sweep:
            ctx.sweeps[name] = (started, complete)
        return listings
    if name == "telegram":
        return await telegram.scrape(ctx)
    if name == "fb_groups":
        # Free with the logged-in spare account; otherwise Apify, paid per post.
        return await (facebook.scrape_groups(ctx) if facebook.logged_in() else social.scrape_fb_groups(ctx))
    if name == "instagram":
        return await (instagram.scrape(ctx) if instagram.logged_in() else social.scrape_instagram(ctx))
    if name == "websites":
        return await websites.scrape(ctx, max_pages=config.website_pages)
    raise ValueError(f"unknown source {name}")


async def refresh_saved(ctx: Context) -> dict[str, int]:
    """Re-check saved listings for price changes and sold/removed status."""
    counts = {"checked": 0, "price": 0, "status": 0}
    state = {"browser": config.marketplace_browser}
    for item in ctx.db.saved_listings():
        if item["status"] in ("sold", "removed"):
            continue
        fresh = None
        try:
            if item["source"] == "bazaraki":
                html = await browser.fetch(item["url"], ready=lambda h: "__next_f" in h) if config.bazaraki_browser \
                    else None
                html = html or await ctx.monid.fetch_html(item["url"])
                fresh = bazaraki.parse_detail(html, item["source_id"])
                if fresh is None and ("404" in html[:5000] or "not found" in html[:20000].lower()):
                    ctx.db.set_status(item["id"], "removed")
                    counts["status"] += 1
            elif item["source"] == "fb_marketplace":
                html = await fb_marketplace.fetch(ctx, item["url"], state)
                fresh = fb_marketplace.parse_item(html, item["source_id"])
        except BudgetExceeded:
            break
        except MonidError as e:
            ctx.note(f"saved: {item['url']} failed: {e}")
            continue
        counts["checked"] += 1
        if fresh:
            result = ctx.db.upsert(fresh)
            if result in counts:
                counts[result] += 1
    return counts


async def run(db: DB, trigger: str = "manual", sources: list[str] | None = None,
              force_sweep: bool = False) -> dict[str, Any]:
    if _lock.locked():
        return {"status": "already running"}
    async with _lock, browser.session(), facebook.session():
        run_id = db.start_run(trigger)
        monid = Monid(run_budget(db))
        ctx = Context(db=db, monid=monid)
        summary: dict[str, Any] = {"sources": {}}
        status = "ok"
        try:
            try:
                await discovery.discover(ctx)
            except Exception as e:
                ctx.note(f"discovery failed: {e}")
            off = settings(db)["sources_off"]
            for name in sources or [s for s in config.sources if s not in off]:
                started = time.time()
                stats = {"found": 0, "new": 0, "price": 0, "status": 0}
                try:
                    listings = await _source(ctx, name, force_sweep)
                    for l in {l.source_id: l for l in listings}.values():
                        stats["found"] += 1
                        result = db.upsert(l)
                        if result in stats:
                            stats[result] += 1
                    if name in ctx.sweeps:
                        swept_at, complete = ctx.sweeps[name]
                        stats["sweep"] = "complete" if complete else "incomplete"
                        if complete:
                            removed = db.mark_unseen(name, swept_at, stats["found"])
                            if removed < 0:
                                ctx.note(f"{name}: sweep saw too few listings; not marking anything removed")
                            else:
                                stats["removed"] = removed
                            db.set(f"sweep:{name}", int(time.time()))
                except BudgetExceeded as e:
                    ctx.note(f"{name}: {e}")
                    stats["error"] = "budget reached"
                except Exception as e:
                    log.exception("source %s failed", name)
                    stats["error"] = str(e)[:300]
                    status = "partial"
                stats["seconds"] = round(time.time() - started)
                summary["sources"][name] = stats
            try:
                summary["saved"] = await refresh_saved(ctx)
            except Exception as e:
                ctx.note(f"saved refresh failed: {e}")
            summary["expired"] = db.expire_social(config.social_max_age_days)
            summary["purged"] = db.purge()
            summary["sources_disabled"] = db.prune_channels()
        finally:
            await monid.close()
            summary["notes"] = ctx.notes[-30:]
            summary["cost_usd"] = round(monid.spent, 4)
            db.finish_run(run_id, status, summary, monid.spent)
        return {"status": status, **summary}
