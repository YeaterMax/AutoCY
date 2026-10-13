"""Find new Telegram channels/groups, Facebook groups and Instagram accounts that post cars."""

import re
import time

from .db import DB
from .monid import BudgetExceeded, MonidError
from .sources import telegram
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
}

QUERIES = {
    "telegram": ["t.me cyprus cars for sale", "t.me авто кипр продажа", "t.me машины кипр", "t.me αυτοκίνητα κύπρος"],
    "fb_group": ["facebook group cars for sale cyprus", "facebook группа продажа авто кипр",
                 "facebook ομάδα αυτοκίνητα πωλήσεις κύπρος", "facebook group used cars limassol"],
    "instagram": ["instagram car dealer cyprus cars for sale", "instagram авто кипр продажа",
                  "instagram αυτοκίνητα πωλήσεις κύπρος"],
}
_TG = re.compile(r"t\.me/(?:s/)?([A-Za-z][A-Za-z0-9_]{4,31})(?:[/?]|$)")
_FB = re.compile(r"facebook\.com/groups/([A-Za-z0-9_.\-]+)")
_IG = re.compile(r"instagram\.com/([A-Za-z0-9_.]{3,30})/?(?:\?|$)")
_IG_SKIP = {"p", "reel", "reels", "explore", "stories", "accounts", "tv"}
DISCOVERY_EVERY = 7 * 86400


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
    return added


async def discover(ctx: Context, force: bool = False) -> int:
    seed(ctx.db)
    last = ctx.db.get("last_discovery", 0)
    if not force and time.time() - last < DISCOVERY_EVERY:
        return 0
    added = await _web(ctx)
    if telegram.account_ready():
        try:
            added += await telegram.discover_with_account(ctx)
        except Exception as e:
            ctx.note(f"discovery: telegram search failed: {e}")
    ctx.db.set("last_discovery", int(time.time()))
    ctx.note(f"discovery: {added} new sources")
    return added
