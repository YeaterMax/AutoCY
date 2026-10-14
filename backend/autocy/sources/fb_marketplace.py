"""Facebook Marketplace vehicles, logged out, through Monid's page fetcher."""

import re
import time
from typing import Optional

from .. import parse, vocab
from ..models import Listing
from .base import Context, iter_json_objects

SOURCE = "fb_marketplace"
FEED_URL = ("https://www.facebook.com/marketplace/{center}/vehicles"
            "?sortBy=creation_time_descend&exact=false&radius={radius}")
ITEM_URL = "https://www.facebook.com/marketplace/item/{id}/"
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
    # The vehicles category also has bikes, boats and junk; keep what reads like a car.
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


def split(band: Band) -> list[Band]:
    lo, hi = band
    if lo is None and hi is None:
        return list(BANDS)
    if hi is None:
        return [(lo, lo * 2), (lo * 2, None)]
    lo = lo or 0
    if hi - lo < 1000:
        return []
    mid = (lo + hi) // 2 // 100 * 100
    return [(lo or None, mid), (mid, hi)]


def feed_url(center: str, radius: int, band: Band) -> str:
    url = FEED_URL.format(center=center, radius=radius)
    if band[0] is not None:
        url += f"&minPrice={band[0]}"
    if band[1] is not None:
        url += f"&maxPrice={band[1]}"
    return url


async def scrape(ctx: Context, center: str, radius: int, max_pages: int) -> list[Listing]:
    out: list[Listing] = []
    queue: list[Band] = [(None, None)]
    pages = 0
    while queue and pages < max_pages:
        band = queue.pop(0)
        url = feed_url(center, radius, band)
        listings, times, cy_share = [], [], 1.0
        for _attempt in range(2):  # logged-out pages sometimes come back as a bare login wall
            pages += 1
            listings, times, cy_share = parse_feed(await ctx.monid.fetch_html(url, wait_ms=4000))
            if times:
                break
        if times and cy_share < 0.5:
            ctx.note(f"fb_marketplace: '{center}' resolved outside Cyprus; set AUTOCY_FB_CENTER to a Cypriot city")
            break
        out += listings
        key = f"fbm_seen:{center}:{radius}:{band[0]}-{band[1]}"
        since = ctx.db.get(key) or time.time() - FIRST_WINDOW
        ctx.db.set(key, int(time.time()))
        if len(times) >= 20 and min(times) > since:
            queue += split(band)  # the page didn't reach back to our last visit: look closer
    if queue:
        ctx.note(f"fb_marketplace: stopped at {max_pages} pages with {len(queue)} price bands unchecked")
    return out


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
