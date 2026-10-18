"""Facebook groups and Instagram, through Monid's Apify scrapers (charged per post)."""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .. import parse
from ..config import config
from ..models import Listing
from ..monid import BudgetExceeded
from .base import Context

log = logging.getLogger("autocy")


def _iso(ts: Optional[str]) -> Optional[int]:
    if not ts:
        return None
    try:
        return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _since(ch: dict, default_days: int) -> str:
    last = ch.get("last_checked")
    start = datetime.fromtimestamp(last, timezone.utc) - timedelta(hours=6) if last else \
        datetime.now(timezone.utc) - timedelta(days=default_days)
    return start.strftime("%Y-%m-%d")


def _sale_listing(source: str, source_id: str, url: str, title: str, text: str, **kw: Any) -> Optional[Listing]:
    full = f"{title}\n{text}".strip()
    if len(full) < 12 or not parse.is_car_for_sale(full) or parse.is_north(full):
        return None
    title = title or next((ln.strip() for ln in text.splitlines() if len(ln.strip()) > 3), text[:80])
    l = parse.enrich(Listing(source=source, source_id=source_id, url=url, title=title[:140],
                             description=text[:4000], **kw))
    return l if l.make and (l.price or l.year) else None


# --- Facebook groups ---------------------------------------------------------

def fb_post_to_listing(p: dict) -> Optional[Listing]:
    images = []
    for a in p.get("attachments") or []:
        uri = (a.get("photo_image") or a.get("image") or {}).get("uri") or a.get("thumbnail")
        if uri and uri not in images:
            images.append(uri)
    title = (p.get("title") or "").replace("\n", " ")
    text = p.get("text") or ""
    if p.get("price"):
        text += f"\nPrice: {p['price']}"
    if p.get("location"):
        text += f"\n{p['location']}"
    return _sale_listing(
        "fb_groups", str(p.get("id") or p.get("legacyId") or p.get("url")), p.get("url") or p.get("facebookUrl"),
        title, text, images=images[:12], seller=(p.get("user") or {}).get("name"),
        channel=p.get("groupTitle"), posted_at=_iso(p.get("time")), location=p.get("location"))


async def _each(channels: list[dict], concurrency: int, fn) -> list[Listing]:
    """Run fn(channel) for every channel, a few at a time; one failing channel doesn't stop the others."""
    sem = asyncio.Semaphore(concurrency)
    out: list[Listing] = []

    async def one(ch: dict) -> None:
        async with sem:
            try:
                out.extend(await fn(ch))
            except BudgetExceeded:
                raise
            except Exception as e:
                log.info("%s %s failed: %s", ch["platform"], ch["handle"], e)

    await asyncio.gather(*[one(ch) for ch in channels])
    return out


def _limit(ch: dict, first: int, later: int) -> int:
    """First visit reads back `backfill_days` (up to `first` posts); later visits only what is new."""
    return later if ch.get("last_checked") else first


async def scrape_fb_groups(ctx: Context, concurrency: int = 4) -> list[Listing]:
    async def group(g: dict) -> list[Listing]:
        posts = _limit(g, first=150, later=40)
        items = await ctx.monid.run("apify", "/apify/facebook-groups-scraper", estimate=0.001 + 0.0026 * posts,
                                    timeout=600, body={"startUrls": [{"url": g["handle"]}], "resultsLimit": posts,
                                                       "viewOption": "CHRONOLOGICAL",
                                                       "onlyPostsNewerThan": _since(g, config.backfill_days)})
        found = [l for p in items or [] if isinstance(p, dict) and (l := fb_post_to_listing(p))]
        title = next((p.get("groupTitle") for p in items or [] if isinstance(p, dict) and p.get("groupTitle")), "")
        ctx.db.update_channel("fb_group", g["handle"], last_checked=int(time.time()), hits=g["hits"] + len(found),
                              checks=g["checks"] + 1, **({"title": title} if title else {}))
        return found

    return await _each(ctx.db.channels("fb_group"), concurrency, group)


# --- Instagram ---------------------------------------------------------------

def ig_post_to_listing(p: dict) -> Optional[Listing]:
    images = [u for u in [p.get("displayUrl"), *(p.get("images") or [])] if u]
    return _sale_listing(
        "instagram", str(p.get("id") or p.get("shortCode")), p.get("url"), "", p.get("caption") or "",
        images=list(dict.fromkeys(images))[:12], seller="@" + p["ownerUsername"] if p.get("ownerUsername") else None,
        channel=p.get("ownerUsername"), posted_at=_iso(p.get("timestamp")), location=p.get("locationName"))


def ig_url(ch: dict) -> str:
    if ch["kind"] == "hashtag":
        return f"https://www.instagram.com/explore/tags/{ch['handle'].lstrip('#')}/"
    return f"https://www.instagram.com/{ch['handle'].lstrip('@')}/"


async def scrape_instagram(ctx: Context, concurrency: int = 4) -> list[Listing]:
    async def account(ch: dict) -> list[Listing]:
        posts = _limit(ch, first=40, later=15)
        items = await ctx.monid.run("apify", "/apify/instagram-api-scraper", estimate=0.001 + 0.0014 * posts,
                                    timeout=600, body={"directUrls": [ig_url(ch)], "resultsType": "posts",
                                                       "resultsLimit": posts,
                                                       "onlyPostsNewerThan": _since(ch, config.backfill_days)})
        found = [l for p in items or [] if isinstance(p, dict) and (l := ig_post_to_listing(p))]
        ctx.db.update_channel("instagram", ch["handle"], last_checked=int(time.time()), hits=ch["hits"] + len(found),
                              checks=ch["checks"] + 1)
        # Accounts that keep posting cars in a hashtag are worth following directly.
        if ch["kind"] == "hashtag":
            for l in found:
                if l.channel:
                    ctx.db.add_channel("instagram", l.channel, l.channel, "profile")
        return found

    return await _each(ctx.db.channels("instagram"), concurrency, account)
