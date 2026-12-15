"""Find new Telegram channels/groups, Facebook groups and Instagram accounts that post cars."""

import re
import time
from urllib.parse import urlparse

from .db import DB
from .monid import BudgetExceeded, MonidError
from .sources import facebook, telegram
from .sources.base import Context

# Known sources to start from; discovery adds more over time.
SEEDS = {
    "telegram": [("cypruscar_sale", "Cyprus Car – Sale", "channel"), ("cars_in_cyprus", "Cars in Cyprus", "channel"),
                 ("CyprusCarsSaleRent", "Cyprus Cars Sale", "channel"), ("cypruscars", "Cyprus Cars", "channel"),
                 ("autoCyprusChat", "Auto Cyprus Chat", "group")],
    "fb_group": [("https://www.facebook.com/groups/648555058612173/",
                  "Продажа и покупка автомобилей на Кипре. Cyprus cars", "group")],
    "instagram": [("carsforsalecyprus", "#carsforsalecyprus", "hashtag"), ("cypruscars", "#cypruscars", "hashtag"),
                  ("usedcarscyprus", "#usedcarscyprus", "hashtag"), ("weels_cyprus", "weels_cyprus", "profile")],
    "website": [("https://motoraki.com/car-search/", "Motoraki", "aggregator"),
                ("https://www.cypruscardeals.com/", "Cyprus Car Deals", "classifieds"),
                ("https://www.cypruscarsforsale.com/", "Cyprus Cars For Sale", "classifieds"),
                ("https://www.offer.com.cy/en/cyprus-cars/20-8/", "offer.com.cy", "classifieds"),
                ("https://carmarket.cy/", "CarMarket.cy", "classifieds"),
                ("https://www.car.cy/", "car.cy", "classifieds"),
                ("https://usedcarssales.cy/", "Used Cars Sales", "dealer"),
                ("https://ilamiamotors.com/", "Ilamia Motors", "dealer"),
                ("https://www.andys-motors.com/", "Andys Motors", "dealer")],
}

QUERIES = {
    "telegram": ["t.me cyprus cars for sale", "t.me авто кипр продажа", "t.me машины кипр", "t.me αυτοκίνητα κύπρος",
                 "t.me авто лимассол", "t.me авто пафос", "t.me авто ларнака", "t.me cyprus auto market"],
    "fb_group": ["facebook group cars for sale cyprus", "facebook группа продажа авто кипр",
                 "facebook ομάδα αυτοκίνητα πωλήσεις κύπρος", "facebook group used cars limassol",
                 "facebook group cars nicosia", "facebook group cars paphos", "facebook group cars larnaca",
                 "facebook group cheap cars cyprus", "facebook ομάδα αγοραπωλησίες αυτοκινήτων κύπρος"],
    "instagram": ["instagram car dealer cyprus cars for sale", "instagram авто кипр продажа",
                  "instagram αυτοκίνητα πωλήσεις κύπρος", "instagram used cars limassol", "instagram cars paphos"],
    "website": ["used cars for sale cyprus dealer", "used car dealer limassol stock", "used car dealer nicosia",
                "used car dealer larnaca", "used car dealer paphos", "cars for sale cyprus classifieds",
                "μεταχειρισμένα αυτοκίνητα κύπρος έκθεση", "αυτοκίνητα προς πώληση λεμεσός",
                "подержанные автомобили кипр продажа", "japanese used cars cyprus dealer"],
}
# Facebook's own group search (logged-in account).
FB_GROUP_SEARCHES = ["cars cyprus", "cars for sale cyprus", "авто кипр", "машины кипр", "αυτοκίνητα κύπρος",
                     "cars limassol", "cars paphos", "cars larnaca", "cars nicosia"]
# Search hits that are never a single car site of their own.
_NOT_WEBSITES = ("facebook.", "instagram.", "t.me", "youtube.", "tiktok.", "bazaraki.", "twitter.", "x.com",
                 "linkedin.", "wikipedia.", "tripadvisor.", "kayak.", "rent", "olx.", "autotrader.co.uk", "google.")
_TG = re.compile(r"t\.me/(?:s/)?([A-Za-z][A-Za-z0-9_]{4,31})(?:[/?]|$)")
_FB = re.compile(r"facebook\.com/groups/([A-Za-z0-9_.\-]+)")
_IG = re.compile(r"instagram\.com/([A-Za-z0-9_.]{3,30})/?(?:\?|$)")
_IG_SKIP = {"p", "reel", "reels", "explore", "stories", "accounts", "tv"}
DISCOVERY_EVERY = 3 * 86400


def seed(db: DB) -> None:
    for platform, rows in SEEDS.items():
        for handle, title, kind in rows:
            db.add_channel(platform, handle, title, kind)


async def _web(ctx: Context) -> int:
    added = 0
    for platform, queries in QUERIES.items():
        for q in queries:
            try:
                out = await ctx.monid.run("search1api", "/search", estimate=0.001,
                                          body={"query": q, "max_results": 20})
            except BudgetExceeded:
                return added
            except MonidError as e:
                ctx.note(f"discovery: {q!r} failed: {e}")
                continue
            for r in (out or {}).get("results") or []:
                link, title = r.get("link") or r.get("url") or "", r.get("title") or ""
                text = title  # snippets mention cars in passing too often (news channels etc.)
                if platform == "telegram" and (m := _TG.search(link)):
                    if telegram.looks_relevant(text, m.group(1)):
                        added += ctx.db.add_channel("telegram", m.group(1), title.replace("Telegram: View ", ""))
                elif platform == "fb_group" and (m := _FB.search(link)):
                    if telegram.looks_relevant(text, m.group(1)):
                        url = f"https://www.facebook.com/groups/{m.group(1)}/"
                        added += ctx.db.add_channel("fb_group", url, title.replace(" - Facebook", ""), "group")
                elif platform == "instagram" and (m := _IG.search(link)) and m.group(1) not in _IG_SKIP:
                    if telegram.looks_relevant(text, m.group(1)):
                        added += ctx.db.add_channel("instagram", m.group(1), title, "profile")
                elif platform == "website" and link.startswith("http") and not any(x in link for x in _NOT_WEBSITES):
                    domain = urlparse(link).netloc.removeprefix("www.")
                    if telegram.looks_relevant(text, domain) and not ctx.db.query(
                            "SELECT 1 FROM channels WHERE platform = 'website' AND handle LIKE ?", [f"%{domain}%"]):
                        added += ctx.db.add_channel("website", link, title[:80], "site")
    return added


async def discover(ctx: Context, force: bool = False) -> int:
    """Look for new channels, groups and sites. Each way of looking has its own timer, so an account connected
    later is used at the next run rather than a week later."""
    seed(ctx.db)
    now = time.time()

    def due(key: str) -> bool:
        return force or now - ctx.db.get(key, 0) >= DISCOVERY_EVERY

    added = 0
    if due("last_discovery"):
        added += await _web(ctx)
        ctx.db.set("last_discovery", int(now))
    if telegram.account_ready() and due("last_discovery:telegram"):
        try:
            added += await telegram.discover_with_account(ctx)
            ctx.db.set("last_discovery:telegram", int(now))
        except Exception as e:
            ctx.note(f"discovery: telegram search failed: {e}")
    if facebook.logged_in() and due("last_discovery:facebook"):
        try:
            added += await facebook.discover_groups(ctx, FB_GROUP_SEARCHES)
            ctx.db.set("last_discovery:facebook", int(now))
        except Exception as e:
            ctx.note(f"discovery: facebook group search failed: {e}")
    if not added:
        return 0
    ctx.note(f"discovery: {added} new sources")
    return added
