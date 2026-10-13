"""Facebook groups and Instagram, through Monid's Apify scrapers (charged per post)."""

import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .. import parse
from ..models import Listing
from .base import Context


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


async def scrape_fb_groups(ctx: Context, per_run: int = 4, posts: int = 8) -> list[Listing]:
    groups = sorted(ctx.db.channels("fb_group"), key=lambda c: c["last_checked"] or 0)[:per_run]
    out: list[Listing] = []
    for g in groups:
        items = await ctx.monid.run("apify", "/apify/facebook-groups-scraper", estimate=0.001 + 0.0026 * posts,
                                    timeout=300, body={"startUrls": [{"url": g["handle"]}], "resultsLimit": posts,
                                                       "viewOption": "CHRONOLOGICAL",
                                                       "onlyPostsNewerThan": _since(g, 3)})
        found = [l for p in items or [] if isinstance(p, dict) and (l := fb_post_to_listing(p))]
        title = next((p.get("groupTitle") for p in items or [] if isinstance(p, dict) and p.get("groupTitle")), "")
        ctx.db.update_channel("fb_group", g["handle"], last_checked=int(time.time()), hits=g["hits"] + len(found),
                              checks=g["checks"] + 1,
                              **({"title": title} if title else {}))
        out += found
    return out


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


async def scrape_instagram(ctx: Context, per_run: int = 3, posts: int = 8) -> list[Listing]:
    chans = sorted(ctx.db.channels("instagram"), key=lambda c: c["last_checked"] or 0)[:per_run]
    out: list[Listing] = []
    for ch in chans:
        items = await ctx.monid.run("apify", "/apify/instagram-api-scraper", estimate=0.001 + 0.0014 * posts,
                                    timeout=300, body={"directUrls": [ig_url(ch)], "resultsType": "posts",
                                                       "resultsLimit": posts, "onlyPostsNewerThan": _since(ch, 7)})
        found = [l for p in items or [] if isinstance(p, dict) and (l := ig_post_to_listing(p))]
        ctx.db.update_channel("instagram", ch["handle"], last_checked=int(time.time()), hits=ch["hits"] + len(found),
                              checks=ch["checks"] + 1)
        out += found
        # Accounts that keep posting cars in a hashtag are worth following directly.
        if ch["kind"] == "hashtag":
            for l in found:
                if l.channel:
                    ctx.db.add_channel("instagram", l.channel, l.channel, "profile")
    return out
