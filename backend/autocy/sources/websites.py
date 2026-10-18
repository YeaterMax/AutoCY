"""Any car website: classifieds, aggregators and dealer stock pages.

Sites differ too much for one parser each, so this reads them generically:
1. schema.org data (JSON-LD Car / Vehicle / Product / Offer), which most dealer sites publish for Google;
2. otherwise "cards": links to detail pages together with the text around them (title, price, year, km),
   read with the same free-text parser used for social posts.
Pagination links ("next", ?page=N, /page/N) are followed within the site. Pages are fetched directly (free);
Monid is only used when a site blocks plain requests.
"""

import asyncio
import json
import logging
import re
import time
from typing import Any, Iterator, Optional
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from selectolax.parser import HTMLParser, Node

from .. import parse
from ..config import config
from ..models import Listing
from ..monid import BudgetExceeded, MonidError
from .base import Context

log = logging.getLogger("autocy")

SOURCE = "websites"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/129.0.0.0 Safari/537.36")
_PAGINATION = re.compile(r"([?&](page|p|pg|paged|start|offset)=\d+)|(/page/\d+)", re.I)
_NEXT_TEXT = re.compile(r"^\s*(next|next page|›|»|>|επόμενη|далее|следующая)\s*$", re.I)
_BLOCKED = ("Just a moment", "cf-browser-verification", "Attention Required", "captcha")
_SKIP_PATH = re.compile(r"/(tag|category|blog|news|about|contact|login|register|account|cart|wishlist|compare|"
                        r"privacy|terms|faq|finance|insurance|services?|parts?)(/|$)", re.I)
VEHICLE_TYPES = {"car", "vehicle", "motorizedvehicle", "product", "individualproduct"}


# --- parsing -----------------------------------------------------------------

def _walk(obj: Any) -> Iterator[dict]:
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _types(o: dict) -> set[str]:
    t = o.get("@type")
    return {str(x).lower() for x in (t if isinstance(t, list) else [t]) if x}


def _num(v: Any) -> Optional[int]:
    if isinstance(v, dict):
        v = v.get("value") or v.get("price")
    if v in (None, ""):
        return None
    digits = re.sub(r"[^\d.]", "", str(v)).split(".")[0]
    return int(digits) if digits else None


def from_json_ld(html: str, page_url: str, domain: str) -> list[Listing]:
    out = []
    tree = HTMLParser(html)
    for node in tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text(strip=True))
        except ValueError:
            continue
        for o in _walk(data):
            if not (_types(o) & VEHICLE_TYPES) or not o.get("name"):
                continue
            offers = o.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            url = urljoin(page_url, str(o.get("url") or offers.get("url") or page_url))
            image = o.get("image")
            images = [image] if isinstance(image, str) else [i for i in (image or []) if isinstance(i, str)]
            brand = o.get("brand")
            brand = brand.get("name") if isinstance(brand, dict) else brand
            l = Listing(
                source=SOURCE, source_id=url, url=url, title=str(o["name"])[:140],
                description=str(o.get("description") or "")[:4000],
                price=_num(offers.get("price")) if isinstance(offers, dict) else None,
                make=parse.canonical_make(brand) if isinstance(brand, str) else None,
                model=o.get("model") if isinstance(o.get("model"), str) else None,
                year=_num(o.get("vehicleModelDate") or o.get("productionDate") or o.get("modelDate")),
                mileage_km=_num(o.get("mileageFromOdometer")),
                fuel=None, gearbox=None, color=o.get("color") if isinstance(o.get("color"), str) else None,
                images=[urljoin(page_url, i) for i in images][:12], channel=domain,
            )
            text = " ".join(str(o.get(k) or "") for k in ("fuelType", "vehicleTransmission", "bodyType",
                                                           "driveWheelConfiguration", "vehicleEngine"))
            l.description = (l.description + "\n" + text).strip()
            l = parse.enrich(l)
            if l.make and (l.price or l.year) and (l.price is None or parse.plausible_price(l.price)):
                out.append(l)
    return out


def _card(a: Node) -> Optional[Node]:
    """Smallest ancestor of a link that looks like one car's card (some text, but not the whole page)."""
    node = a
    for _ in range(6):
        node = node.parent
        if node is None or node.tag in ("body", "html"):
            return None
        n = len(node.text(separator=" ", strip=True))
        if n > 1500:
            return None
        if n >= 25 and (node.css_first("img") is not None or n >= 60):
            return node
    return None


def from_cards(html: str, page_url: str, domain: str) -> list[Listing]:
    tree = HTMLParser(html)
    out: dict[str, Listing] = {}
    for a in tree.css("a[href]"):
        href = urldefrag(urljoin(page_url, a.attributes.get("href") or ""))[0]
        u = urlparse(href)
        if u.netloc.removeprefix("www.") != domain or _PAGINATION.search(href) or _SKIP_PATH.search(u.path):
            continue
        if href in out or len(u.path.strip("/")) < 3 or href.rstrip("/") == page_url.rstrip("/"):
            continue
        card = _card(a)
        if card is None:
            continue
        text = card.text(separator="\n", strip=True)
        if not parse.is_car_for_sale(text) or parse.is_north(text):
            continue
        heading = card.css_first("h1, h2, h3, h4, h5, [class*=title], [class*=name]")
        title = (heading.text(strip=True) if heading else a.text(strip=True)) or text.split("\n")[0]
        img = card.css_first("img")
        src = img and (img.attributes.get("data-src") or img.attributes.get("data-lazy-src")
                       or img.attributes.get("src"))
        l = parse.enrich(Listing(source=SOURCE, source_id=href, url=href, title=title[:140],
                                 description=text[:1500], channel=domain,
                                 images=[urljoin(page_url, src)] if src and not src.startswith("data:") else []))
        if l.make and (l.price or l.year):
            out[href] = l
    return list(out.values())


def next_pages(html: str, page_url: str, domain: str) -> list[str]:
    tree = HTMLParser(html)
    urls = []
    for a in tree.css("a[href]"):
        href = urldefrag(urljoin(page_url, a.attributes.get("href") or ""))[0]
        if urlparse(href).netloc.removeprefix("www.") != domain:
            continue
        rel = (a.attributes.get("rel") or "").lower()
        if "next" in rel or _NEXT_TEXT.match(a.text(strip=True) or "") or _PAGINATION.search(href):
            urls.append(href)
    link = tree.css_first('link[rel="next"]')
    if link and link.attributes.get("href"):
        urls.insert(0, urljoin(page_url, link.attributes["href"]))
    return list(dict.fromkeys(urls))


def parse_page(html: str, page_url: str) -> list[Listing]:
    domain = urlparse(page_url).netloc.removeprefix("www.")
    listings = from_json_ld(html, page_url, domain)
    return listings or from_cards(html, page_url, domain)


# --- fetching ----------------------------------------------------------------

async def _get(http: httpx.AsyncClient, ctx: Context, url: str, use_monid: bool) -> tuple[Optional[str], bool]:
    """Returns (html, needed_monid)."""
    if not use_monid:
        try:
            r = await http.get(url)
            if r.status_code == 200 and not any(b in r.text[:5000] for b in _BLOCKED):
                return r.text, False
            if r.status_code == 404:
                return None, False
        except httpx.HTTPError as e:
            log.info("websites: %s direct fetch failed: %s", url, e)
    try:
        return await ctx.monid.fetch_html(url), True
    except BudgetExceeded:
        raise
    except MonidError as e:
        ctx.note(f"websites: {url} failed: {e}")
        return None, True


async def crawl_site(http: httpx.AsyncClient, ctx: Context, ch: dict, max_pages: int) -> list[Listing]:
    start = ch["handle"]
    domain = urlparse(start).netloc.removeprefix("www.")
    use_monid = ch.get("cursor") == "monid"  # remembered: this site blocks plain requests
    queue, seen, found = [start], set(), {}
    pages = 0
    while queue and pages < max_pages:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        html, via_monid = await _get(http, ctx, url, use_monid)
        pages += 1
        use_monid = use_monid or via_monid
        if not html:
            continue
        new = [l for l in parse_page(html, url) if l.source_id not in found]
        for l in new:
            found[l.source_id] = l
        if new or pages == 1:  # only keep paging while pages still yield cars
            queue += [u for u in next_pages(html, url, domain) if u not in seen]
    complete = not queue
    ctx.db.update_channel("website", start, last_checked=int(time.time()), hits=ch["hits"] + len(found),
                          checks=ch["checks"] + 1, cursor="monid" if use_monid else "",
                          **({"title": domain} if not ch.get("title") else {}))
    if complete and found:
        # Whole stock was read: cars of this site that are no longer listed have been sold.
        ctx.db.execute("UPDATE listings SET status = 'removed' WHERE source = ? AND channel = ? AND status = 'active' "
                       "AND source_id NOT IN (%s)" % ",".join("?" * len(found)), [SOURCE, domain, *found])
    ctx.note(f"websites: {domain}: {len(found)} cars from {pages} pages{'' if complete else ' (page limit)'}")
    return list(found.values())


async def scrape(ctx: Context, max_pages: int = 60, concurrency: int = 4) -> list[Listing]:
    sites = ctx.db.channels("website")
    sem = asyncio.Semaphore(concurrency)
    out: list[Listing] = []
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, verify=config.ca_bundle or True,
                                 headers={"User-Agent": UA, "Accept-Language": "en,el;q=0.8"}) as http:
        async def one(ch: dict) -> None:
            async with sem:
                try:
                    out.extend(await crawl_site(http, ctx, ch, max_pages))
                except BudgetExceeded:
                    raise
                except Exception as e:
                    ctx.note(f"websites: {ch['handle']} failed: {e}")

        await asyncio.gather(*[one(ch) for ch in sites])
    return out
