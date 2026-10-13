"""Facebook Marketplace vehicles, logged out, through Monid's page fetcher."""

import re
from typing import Optional

from .. import parse, vocab
from ..models import Listing
from .base import Context, iter_json_objects

SOURCE = "fb_marketplace"
CITY_URL = "https://www.facebook.com/marketplace/{city}/vehicles?sortBy=creation_time_descend&exact=false"
ITEM_URL = "https://www.facebook.com/marketplace/item/{id}/"


def _district(display: Optional[str], city: Optional[str]) -> Optional[str]:
    for text in (display, city):
        if text:
            d = parse.find_district(text.lower())
            if d:
                return d
    return None


def to_listing(item: dict) -> Optional[Listing]:
    if item.get("__typename") != "GroupCommerceProductItem" or not item.get("id"):
        return None
    title = (item.get("marketplace_listing_title") or item.get("custom_title") or "").strip()
    geo = ((item.get("location") or {}).get("reverse_geocode") or {})
    display = (geo.get("city_page") or {}).get("display_name")
    city = geo.get("city")
    location = display or city
    if any(parse.is_north(t) for t in (city, display) if t):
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


def parse_page(html: str) -> list[Listing]:
    seen, out = set(), []
    for item in iter_json_objects(html, '"listing":'):
        if isinstance(item, dict):
            l = to_listing(item)
            if l and l.source_id not in seen:
                seen.add(l.source_id)
                out.append(l)
    return out


async def scrape(ctx: Context, cities: list[str]) -> list[Listing]:
    out: list[Listing] = []
    for city in cities:
        url = CITY_URL.format(city=city)
        listings: list[Listing] = []
        for _attempt in range(2):  # logged-out pages sometimes come back as a bare login wall
            listings = parse_page(await ctx.monid.fetch_html(url, wait_ms=4000))
            if listings:
                break
        if not listings:
            ctx.note(f"fb_marketplace: no listings for {city}")
        out += listings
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
