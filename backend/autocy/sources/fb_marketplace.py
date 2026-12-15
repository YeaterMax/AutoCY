"""Facebook Marketplace vehicles, logged out: the free server browser first, Monid's page fetcher as fallback."""

import asyncio
import random
import re
import time
from typing import Optional
from urllib.parse import quote

from .. import parse, vocab
from ..models import Listing
from . import browser, facebook
from .base import Context, iter_json_objects

SOURCE = "fb_marketplace"
FEED_URL = ("https://www.facebook.com/marketplace/{center}/vehicles"
            "?sortBy=creation_time_descend&exact=false&radius={radius}")
# With search words, Marketplace's search page (the vehicles feed ignores its query parameter).
SEARCH_URL = ("https://www.facebook.com/marketplace/{center}/search/"
              "?query={query}&sortBy=creation_time_descend&exact=true&radius={radius}")
ITEM_URL = "https://www.facebook.com/marketplace/item/{id}/"
# Search results aren't limited to vehicles: titles that name a part (wheels, a 19" rim, an engine...).
_PART_TITLE = re.compile(r"\b(wheels?|rims?|alloys|tyres?|tires|engine|mixani|gearbox|headlights?|bumper|seats|"
                         r"mirrors?|ζάντες|ζαντες|диски|двигатель|колеса)\b|\b\d{2}\s*(\"|”|''|inch)", re.I)
# Logged out, a feed page shows only the newest ~24 listings. When a page is all newer than our last visit,
# we may have missed some, so the feed is split into price bands (and bands into halves) until it isn't.
BANDS = [(None, 2000), (2000, 4000), (4000, 6000), (6000, 9000), (9000, 13000), (13000, 20000), (20000, 35000),
         (35000, None)]
FIRST_WINDOW = 48 * 3600


def _district(display: Optional[str], city: Optional[str]) -> Optional[str]:
    for text in (display, city):
        if text:
            d = parse.find_district(text.lower())
            if d:
                return d
    return None


def looks_cypriot(display: Optional[str], city: Optional[str]) -> bool:
    """Unknown place names make Facebook fall back to the US ("Richmond, Virginia"); keep only Cyprus."""
    text = " ".join(t for t in (display, city) if t)
    if not text:
        return True
    if parse._GREEK.search(text) or "cyprus" in text.lower() or _district(display, city):
        return True
    return "," not in (display or "")  # Cypriot villages show as a bare name; foreign places as "Town, State"


def to_listing(item: dict) -> Optional[Listing]:
    if item.get("__typename") != "GroupCommerceProductItem" or not item.get("id"):
        return None
    title = (item.get("marketplace_listing_title") or item.get("custom_title") or "").strip()
    geo = ((item.get("location") or {}).get("reverse_geocode") or {})
    display = (geo.get("city_page") or {}).get("display_name")
    city = geo.get("city")
    if any(parse.is_north(t) for t in (city, display) if t) or not looks_cypriot(display, city):
        return None
    subtitles = [s.get("subtitle", "") for s in item.get("custom_sub_titles_with_rendering_flags") or []]
    price = (item.get("listing_price") or {}).get("amount")
    photo = ((item.get("primary_listing_photo") or {}).get("image") or {}).get("uri")
    status = "sold" if item.get("is_sold") else "pending" if item.get("is_pending") else "active"
    l = Listing(
        source=SOURCE,
        source_id=str(item["id"]),
        url=ITEM_URL.format(id=item["id"]),
        title=title.split("\n")[0][:140] or "Marketplace vehicle",
        description="\n".join([*title.split("\n")[1:], *[s for s in subtitles if s]]).strip(),
        price=int(float(price)) if price and parse.plausible_price(int(float(price))) else None,
        location=(display or "").replace(", Cyprus", "") or city,
        district=_district(display, city),
        images=[photo] if photo else [],
        seller=(item.get("marketplace_listing_seller") or {}).get("name"),
        posted_at=item.get("creation_time"),
        status=status,
    )
    text = f"{l.title}\n{l.description}".lower()
    if parse._contains(text, vocab.PARTS) or parse._contains(text, vocab.NOT_FOR_SALE) or parse._TYRE.search(text):
        return None
    l = parse.enrich(l)
    price = l.price or 0
    if _PART_TITLE.search(l.title) and (price < 3000 or (not l.year and price < 8000)):
        return None
    # The vehicles category (and search results) also have bikes, boats, parts and junk; keep what reads like a car.
    if not l.year and l.price is not None and l.price < 1000:
        return None
    return l if (l.make or l.year) else None


def _raw_items(html: str) -> list[dict]:
    seen, out = set(), []
    for item in iter_json_objects(html, '"listing":'):
        if isinstance(item, dict) and item.get("__typename") == "GroupCommerceProductItem" and item.get("id"):
            if item["id"] not in seen:
                seen.add(item["id"])
                out.append(item)
    return out


def parse_page(html: str) -> list[Listing]:
    return [l for item in _raw_items(html) if (l := to_listing(item))]


def parse_feed(html: str) -> tuple[list[Listing], list[int], float]:
    """Listings kept, creation times of every item on the page, and the share of items located in Cyprus."""
    items = _raw_items(html)
    times = [int(i["creation_time"]) for i in items if i.get("creation_time")]
    cy = 0
    for i in items:
        geo = ((i.get("location") or {}).get("reverse_geocode") or {})
        if looks_cypriot((geo.get("city_page") or {}).get("display_name"), geo.get("city")):
            cy += 1
    share = cy / len(items) if items else 1.0
    if share < 0.5:  # the location fell back to somewhere abroad: discard the whole page
        return [], times, share
    return [l for i in items if (l := to_listing(i))], times, share


Band = tuple[Optional[int], Optional[int]]


def split(band: Band, min_width: int = 1000) -> list[Band]:
    lo, hi = band
    if lo is None and hi is None:
        return list(BANDS)
    if hi is None:
        return [(lo, lo * 2), (lo * 2, None)]
    lo = lo or 0
    if hi - lo < min_width:
        return []
    mid = (lo + hi) // 2 // 100 * 100
    return [(lo or None, mid), (mid, hi)]


def feed_url(center: str, radius: int, band: Band, query: str = "") -> str:
    url = (SEARCH_URL.format(center=center, radius=radius, query=quote(query.strip())) if query.strip()
           else FEED_URL.format(center=center, radius=radius))
    if band[0] is not None:
        url += f"&minPrice={band[0]}"
    if band[1] is not None:
        url += f"&maxPrice={band[1]}"
    return url


def _ready(html: str) -> bool:
    return "GroupCommerceProductItem" in html


async def fetch(ctx: Context, url: str, state: dict) -> str:
    """Fetch a Marketplace page: as the logged-in spare account if connected (free; logged out, Facebook sends
    data-centre addresses to the login page), else with the anonymous browser, else through Monid."""
    if state.setdefault("account", facebook.logged_in()):
        html = await facebook.fetch_page(url, _ready)
        if html:
            state["free"] = state.get("free", 0) + 1
            await asyncio.sleep(random.uniform(1.5, 4))  # one page at a time, at a person's pace
            return html
        state["account"] = False
        ctx.note("fb_marketplace: the Facebook account couldn't load Marketplace; reconnect it on the Sources page")
    if state.get("browser"):
        html = await browser.fetch(url, ready=_ready, timeout_s=24, give_up=lambda u: "/login" in u)
        if html:
            state["fails"] = 0
            state["free"] = state.get("free", 0) + 1
            return html
        state["fails"] = state.get("fails", 0) + 1
        if state["fails"] >= 3:  # blocked: stop trying the browser for the rest of this run
            state["browser"] = False
            ctx.note("fb_marketplace: free browser blocked, using Monid")
    return await ctx.monid.fetch_html(url, wait_ms=4000)


async def _fetch_band(ctx: Context, url: str, state: dict) -> tuple[list[Listing], list[int], float, int]:
    used = 0
    listings, times, share = [], [], 1.0
    for _attempt in range(2):  # logged-out pages sometimes come back as a bare login wall
        used += 1
        via_browser = state.get("browser")
        listings, times, share = parse_feed(await fetch(ctx, url, state))
        if times and share < 0.5 and via_browser and state.get("browser"):
            # Facebook placed the server (US) in its own area instead of Cyprus: only Monid works then.
            state["browser"], state["free"] = False, 0
            ctx.note("fb_marketplace: free browser got listings from abroad, using Monid")
            listings, times, share = parse_feed(await ctx.monid.fetch_html(url, wait_ms=4000))
        if times:
            break
    return listings, times, share, used


def _match_share(listings: list[Listing], query: str) -> float:
    words = [w for w in query.lower().split() if len(w) > 1]
    if not listings or not words:
        return 1.0
    hits = sum(all(w in f"{l.title} {l.make or ''} {l.model or ''}".lower() for w in words) for l in listings)
    return hits / len(listings)


async def scrape(ctx: Context, center: str, radius: int, max_pages: int, sweep: bool = False,
                 concurrency: int = 5, use_browser: bool = False, query: str = "",
                 band: Band = (None, None), use_account: bool = True) -> tuple[list[Listing], bool]:
    """Read the island-wide vehicles feed, newest first. Returns (listings, complete).

    A logged-out page shows only ~24 listings, so a full page means there may be more: the price range is then
    split into bands, and bands into halves, until every slice fits on one page. A normal run only splits when
    the page is entirely newer than the previous visit; a sweep splits every full page to list everything.
    """
    out: list[Listing] = []
    queue: list[Band] = [band]
    pages, errors = 0, 0
    state = {"browser": use_browser, "account": use_account and facebook.logged_in()}
    while queue and pages < max_pages:
        state.setdefault("account", facebook.logged_in())
        # The account reads one page at a time; anonymous browser tabs are heavy on RAM.
        n = min(1 if state["account"] else 3 if state["browser"] else concurrency, max_pages - pages)
        batch, queue = queue[:n], queue[n:]
        results = await asyncio.gather(*[_fetch_band(ctx, feed_url(center, radius, b, query), state) for b in batch],
                                       return_exceptions=True)
        for band, res in zip(batch, results):
            if isinstance(res, BaseException):
                errors += 1
                ctx.note(f"fb_marketplace: {band} failed: {res}")
                pages += 1
                continue
            listings, times, cy_share, used = res
            pages += used
            if times and cy_share < 0.5:
                ctx.note(f"fb_marketplace: '{center}' resolved outside Cyprus; set AUTOCY_FB_CENTER to a Cypriot city")
                return out, False
            if not times:
                errors += 1
                if state.get("account"):
                    ctx.note(f"fb_marketplace: a page loaded as the account had no listings ({band})")
            out += listings
            key = f"fbm_seen:{center}:{radius}:{query + ':' if query else ''}{band[0]}-{band[1]}"
            since = ctx.db.get(key) or time.time() - FIRST_WINDOW
            ctx.db.set(key, int(time.time()))
            full = len(times) >= 20
            # Search results drift into other cars once the matches run out: only split slices that still match.
            if full and query and _match_share(listings, query) < 0.5:
                full = False
            if full and (sweep or min(times) > since):
                queue += split(band, min_width=200 if sweep else 1000)
    if queue:
        ctx.note(f"fb_marketplace: stopped at {max_pages} pages with {len(queue)} price bands unchecked")
    complete = not queue and errors == 0
    if use_browser:
        ctx.db.set("browser_ok:fb_marketplace", bool(state.get("free")) and state["browser"])
    if sweep:
        ctx.note(f"fb_marketplace: sweep read {pages} pages, {len({l.source_id for l in out})} cars"
                 + ("" if complete else " (incomplete)"))
    return out, complete


def parse_item(html: str, item_id: str) -> Optional[Listing]:
    """Find the listing on its own item page (used to refresh saved listings)."""
    for item in iter_json_objects(html, '"listing":'):
        if isinstance(item, dict) and str(item.get("id")) == item_id:
            return to_listing(item)
    m = re.search(r'"is_sold":(true|false)', html)
    if m:
        return Listing(source=SOURCE, source_id=item_id, url=ITEM_URL.format(id=item_id), title="",
                       status="sold" if m.group(1) == "true" else "active")
    return None
