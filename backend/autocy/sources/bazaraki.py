"""Bazaraki cars. Pages embed the adverts as JSON (Next.js flight data), sorted newest first."""

import json
import re
from typing import Optional

from .. import parse
from ..models import Listing
from . import browser
from .base import Context, iter_json_objects, relative_time

SOURCE = "bazaraki"
BASE = "https://www.bazaraki.com"
LIST_URL = BASE + "/car-motorbikes-boats-and-parts/cars-trucks-and-vans/"

_FLIGHT = re.compile(r"self\.__next_f\.push\((\[.*?\])\)</script>", re.S)
_KM = re.compile(r"([\d.,\s]+)\s*km", re.I)


def _flight_text(html: str) -> str:
    parts = []
    for chunk in _FLIGHT.findall(html):
        try:
            value = json.loads(chunk)
        except ValueError:
            continue
        if len(value) > 1 and isinstance(value[1], str):
            parts.append(value[1])
    return "".join(parts) or html


def _model_from_title(title: str, make: Optional[str]) -> Optional[str]:
    rest = title
    if make and rest.lower().startswith(make.lower()):
        rest = rest[len(make):]
    rest = re.split(r"\s\d[,.]\d\s*L\b|\s(?:19|20)\d\d\b|\sElectric\b", rest)[0].strip(" -")
    return rest or None


def to_listing(ad: dict) -> Optional[Listing]:
    ancestors = (ad.get("rubric") or {}).get("ancestors") or []
    if len(ancestors) < 2 or ancestors[1].get("slug") != "cars-trucks-and-vans":
        return None
    make = parse.canonical_make(ancestors[2]["name"] if len(ancestors) > 2 else None)
    title = ad.get("title") or ""
    features = [f.get("text", "") for f in ad.get("features") or []]
    l = Listing(
        source=SOURCE,
        source_id=str(ad["id"]),
        url=BASE + ad["url"],
        title=title,
        description=ad.get("description") or "",
        price=int(ad["price_without_currency"]) if str(ad.get("price_without_currency") or "").isdigit() else None,
        make=make,
        model=_model_from_title(title, ancestors[2]["name"] if len(ancestors) > 2 else None),
        location=ad.get("location"),
        images=ad.get("images") or ([ad["first_thumb"]] if ad.get("first_thumb") else []),
        seller=(ad.get("user") or {}).get("name"),
        posted_at=relative_time(ad.get("published")),
    )
    for f in features:
        km = _KM.fullmatch(f.strip())
        if km:
            l.mileage_km = int(re.sub(r"\D", "", km.group(1)) or 0) or None
    if l.location:
        l.district = l.location.split("—")[0].strip() or None
    l.description = " · ".join(features) + (f"\n{l.description}" if l.description else "")
    if ad.get("price_description"):
        l.description += f"\nPrice: {ad['price_description']}"
    return parse.enrich(l)


def parse_page(html: str) -> list[Listing]:
    text = _flight_text(html)
    seen, out = set(), []
    for adverts in iter_json_objects(text, '"adverts":'):
        if not isinstance(adverts, list):
            continue
        for ad in adverts:
            if not isinstance(ad, dict) or "id" not in ad:
                continue
            l = to_listing(ad)
            if l and l.source_id not in seen:
                seen.add(l.source_id)
                out.append(l)
    return out


async def _fetch(ctx: Context, url: str, use_browser: bool) -> str:
    if use_browser:
        html = await browser.fetch(url, ready=lambda h: '"adverts":' in h)
        if html:
            return html
        ctx.note("bazaraki: free browser blocked, using Monid")
    return await ctx.monid.fetch_html(url)


async def scrape(ctx: Context, max_pages: int, use_browser: bool) -> list[Listing]:
    """Fetch newest pages until a page has nothing new (VIP ads repeat on every page)."""
    out: list[Listing] = []
    for page in range(1, max_pages + 1):
        url = LIST_URL if page == 1 else f"{LIST_URL}?page={page}"
        html = await _fetch(ctx, url, use_browser)
        listings = parse_page(html)
        if not listings:
            ctx.note(f"bazaraki: page {page} had no adverts")
            break
        out += listings
        new = [l for l in listings if not ctx.known(SOURCE, l.source_id)]
        if len(new) < 5:
            break
        use_browser = use_browser and browser.last_ok
    return out


def parse_detail(html: str, source_id: str) -> Optional[Listing]:
    """Parse a single advert page (used to refresh saved listings)."""
    text = _flight_text(html)
    decoder = json.JSONDecoder()
    pos = 0
    while (i := text.find(f'{{"id":{source_id},', pos)) >= 0:
        pos = i + 1
        try:
            ad, _ = decoder.raw_decode(text, i)
        except ValueError:
            continue
        if isinstance(ad, dict) and ad.get("rubric") and ad.get("title"):
            return to_listing(ad)
    return None
