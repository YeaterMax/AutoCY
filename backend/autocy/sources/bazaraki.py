"""Bazaraki cars. Pages embed the adverts as JSON (Next.js flight data), sorted newest first."""

import asyncio
import json
import re
import time
from typing import Optional
from urllib.parse import urlencode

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


BLOCKED_KEY = "browser_blocked:bazaraki"
RETRY_BROWSER = 12 * 3600


async def _fetch(ctx: Context, url: str, use_browser: bool) -> str:
    # Cloudflare keeps the server's browser waiting ~45s before it gives up: after a block, go straight to Monid
    # for a while instead of waiting on every page.
    if use_browser and time.time() - (ctx.db.get(BLOCKED_KEY) or 0) > RETRY_BROWSER:
        html = await browser.fetch(url, ready=lambda h: '"adverts":' in h)
        if html:
            ctx.db.set(BLOCKED_KEY, 0)
            return html
        ctx.db.set(BLOCKED_KEY, int(time.time()))
        ctx.note("bazaraki: Cloudflare blocked the server's browser, using Monid")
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


# Bazaraki's path slugs where they differ from the make's name; district slugs as Bazaraki links them.
MAKE_SLUGS = {"Mercedes-Benz": "mercedes"}
DISTRICT_SLUGS = {"Nicosia": "lefkosia-district-nicosia", "Limassol": "lemesos-district-limassol",
                  "Larnaca": "larnaka-district-larnaca", "Paphos": "pafos-district-paphos",
                  "Famagusta": "ammochostos-district"}


def make_slug(make: str) -> str:
    return MAKE_SLUGS.get(make) or re.sub(r"[^a-z0-9]+", "-", make.lower()).strip("-")


def search_url(make: Optional[str] = None, district: Optional[str] = None, price_min: Optional[int] = None,
               price_max: Optional[int] = None, q: str = "", page: int = 1) -> str:
    """A filtered results page. One path filter at a time (make, else district); the rest is filtered locally."""
    url = LIST_URL
    if make:
        url += make_slug(make) + "/"
    elif district in DISTRICT_SLUGS:
        url += DISTRICT_SLUGS[district] + "/"
    params = [(k, v) for k, v in (("q", q.strip()), ("price_min", price_min), ("price_max", price_max),
                                  ("page", page if page > 1 else None)) if v]
    return url + ("?" + urlencode(params) if params else "")


async def search(ctx: Context, use_browser: bool, pages: int = 2, concurrency: int = 5,
                 **filters) -> tuple[list[Listing], bool]:
    """Fetch the newest `pages` result pages for these filters. Returns (listings, every page read).

    Page 1 says how many ads match, so the remaining pages are fetched in parallel."""
    html = await _fetch(ctx, search_url(page=1, **filters), use_browser)
    use_browser = use_browser and browser.last_ok
    out = parse_page(html)
    if not out:
        # An unknown make slug shows no adverts: search the make's name as text instead.
        if filters.get("make") and not filters.get("q"):
            return await search(ctx, use_browser, pages, concurrency, **{**filters, "make": None, "q": filters["make"]})
        return out, False
    if len(out) < PAGE_SIZE or pages <= 1:
        return out, True
    total = total_count(html)
    last = min(pages, -(-total // PAGE_SIZE)) if total else pages
    sem = asyncio.Semaphore(concurrency)

    async def one(page: int) -> list[Listing]:
        async with sem:
            return parse_page(await _fetch(ctx, search_url(page=page, **filters), use_browser))

    results = await asyncio.gather(*[one(n) for n in range(2, last + 1)], return_exceptions=True)
    failed = 0
    for res in results:
        if isinstance(res, BaseException):
            failed += 1
            ctx.note(f"bazaraki: a results page failed: {res}")
        else:
            out += res
    return out, failed == 0 and bool(total) and last * PAGE_SIZE >= total


def page_url(page: int) -> str:
    return LIST_URL if page == 1 else f"{LIST_URL}?page={page}"


_COUNT = re.compile(r'"listing_type":"[a-z]+","count":(\d+)')
PAGE_SIZE = 60


def total_count(html: str) -> Optional[int]:
    m = _COUNT.search(_flight_text(html))
    return int(m.group(1)) if m else None


async def sweep(ctx: Context, use_browser: bool, concurrency: int, max_pages: int = 400) -> tuple[list[Listing], bool]:
    """Read every results page (all ~12k cars). Returns (listings, complete).

    Page 1 states the total number of ads, which gives the number of pages. Pages are fetched in parallel
    batches through Monid, or one by one with the free browser when it gets past Cloudflare.
    """
    found: dict[str, Listing] = {}
    first = await _fetch(ctx, page_url(1), use_browser)
    use_browser = use_browser and browser.last_ok
    count = total_count(first)
    if not count:
        ctx.note("bazaraki: could not read the total number of ads; sweep skipped")
        return [], False
    pages = min(max_pages, -(-count // PAGE_SIZE) + 1)
    for l in parse_page(first):
        found.setdefault(l.source_id, l)
    failed: list[int] = []
    todo = list(range(2, pages + 1))
    for attempt in range(2):  # second pass retries pages that failed
        while todo:
            batch, todo = todo[:1 if use_browser else concurrency], todo[1 if use_browser else concurrency:]
            if use_browser:
                htmls: list = [await _fetch(ctx, page_url(batch[0]), True)]
                use_browser = browser.last_ok
            else:
                htmls = await asyncio.gather(*[ctx.monid.fetch_html(page_url(p)) for p in batch],
                                             return_exceptions=True)
            for p, html in zip(batch, htmls):
                listings = [] if isinstance(html, BaseException) else parse_page(html)
                if not listings:
                    failed.append(p)
                for l in listings:
                    found.setdefault(l.source_id, l)
        todo, failed = failed, []
    complete = not todo and len(found) >= count * 0.9
    ctx.note(f"bazaraki: swept {pages} pages, {len(found)} of {count} ads"
             + ("" if complete else f" (incomplete, {len(todo)} pages failed)"))
    return list(found.values()), complete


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
