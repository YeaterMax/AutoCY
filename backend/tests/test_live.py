import time

from autocy import live, parse
from autocy.db import DB
from autocy.models import Listing
from autocy.sources import bazaraki, fb_marketplace, telegram


def test_bazaraki_search_url_uses_only_known_parameters():
    base = "https://www.bazaraki.com/car-motorbikes-boats-and-parts/cars-trucks-and-vans/"
    assert bazaraki.search_url() == base
    assert bazaraki.search_url(make="BMW", price_max=15000) == base + "bmw/?price_max=15000"
    assert bazaraki.search_url(make="Mercedes-Benz") == base + "mercedes/"
    assert bazaraki.search_url(make="Land Rover", page=2) == base + "land-rover/?page=2"
    assert bazaraki.search_url(district="Limassol", q="yaris") == base + "lemesos-district-limassol/?q=yaris"


def test_marketplace_feed_url_with_query():
    url = fb_marketplace.feed_url("limassol", 200, (5000, 10000), "BMW X5")
    assert "/marketplace/limassol/search/?query=BMW%20X5" in url and "minPrice=5000" in url and "maxPrice=10000" in url
    assert "/vehicles?" in fb_marketplace.feed_url("limassol", 200, (None, None))


def test_plan_asks_each_platform_for_the_filters():
    p = live.plan({"make": ["BMW"], "model": ["X5"], "price_max": 20000.0, "q": ""}, [])
    assert p["bazaraki"]["searches"][0]["make"] == "BMW" and p["bazaraki"]["searches"][0]["price_max"] == 20000
    assert p["fb_marketplace"]["queries"] == [("BMW X5", "BMW")] and p["fb_marketplace"]["band"] == (None, 20000)
    assert p["telegram"]["terms"] == ["BMW", "бмв"]
    # No make and no text: Telegram has nothing to search for; switched-off sources are skipped.
    p = live.plan({"district": ["Paphos"]}, ["fb_marketplace"])
    assert set(p) == {"bazaraki"} and p["bazaraki"]["searches"][0]["district"] == "Paphos"
    assert live.plan({"source": ["websites"]}, []) == {}


def test_sold_posts_are_tagged():
    assert parse.is_sold("SOLD ✅ Toyota Yaris 2015 €8500")
    assert parse.is_sold("Продано! Mazda 3 2014")
    assert parse.is_sold("Πουλήθηκε - Honda Fit")
    assert not parse.is_sold("Toyota Aqua 2016, 9800€, will not be sold as parts")
    assert not parse.is_sold("Selling my Toyota Yaris 2015 €8500")
    l = telegram.message_to_listing("x", 1, "SOLD Toyota Yaris 2015 hybrid 8500€ Limassol", None, [])
    assert l and l.status == "sold"


def test_recently_sold_listings_show_with_their_tag(tmp_path):
    db = DB(tmp_path / "t.db")
    db.upsert(Listing(source="telegram", source_id="a/1", url="u", title="Yaris", status="sold"))
    db.upsert(Listing(source="telegram", source_id="a/2", url="u", title="Aqua"))
    db.upsert(Listing(source="bazaraki", source_id="3", url="u", title="Fit", status="removed"))
    assert sorted(i["status"] for i in db.search({})["items"]) == ["active", "sold"]


async def test_live_search_stores_results_and_reuses_recent_answers(tmp_path, monkeypatch):
    db = DB(tmp_path / "t.db")

    async def fake_bazaraki(ctx, use_browser, pages, *a, **f):
        return [Listing(source="bazaraki", source_id="9", url="u", title="BMW 320d", make="BMW", price=12000)], True

    async def fake_marketplace(ctx, *a, **kw):
        return [Listing(source="fb_marketplace", source_id="7", url="u", title="BMW X1", make="BMW")], True

    async def fake_telegram(ctx, terms):
        assert terms == ["BMW", "бмв"]
        return []

    monkeypatch.setattr(bazaraki, "search", fake_bazaraki)
    monkeypatch.setattr(fb_marketplace, "scrape", fake_marketplace)
    monkeypatch.setattr(telegram, "search", fake_telegram)
    job = live.start(db, {"make": ["BMW"]})
    for _ in range(50):
        if live.status(job)["done"]:
            break
        import asyncio
        await asyncio.sleep(0.05)
    st = live.status(job)
    assert st["done"] and st["sources"]["bazaraki"]["new"] == 1 and st["sources"]["fb_marketplace"]["found"] == 1
    assert db.search({"make": ["BMW"]})["total"] == 2
    assert live.start(db, {"make": ["BMW"]}) == job  # same filters a moment later: no new fetching


async def test_bazaraki_search_falls_back_to_text_for_unknown_make_slug(tmp_path, monkeypatch):
    import gzip
    from pathlib import Path

    from autocy.sources.base import Context

    page = gzip.decompress((Path(__file__).parent / "fixtures" / "bazaraki_list.html.gz").read_bytes()).decode()
    asked = []

    async def fake_fetch(ctx, url, use_browser):
        asked.append(url)
        return "<html>no adverts</html>" if "/tesla-x/" in url else page

    monkeypatch.setattr(bazaraki, "_fetch", fake_fetch)
    ctx = Context(db=DB(tmp_path / "t.db"), monid=None)
    listings, complete = await bazaraki.search(ctx, False, 1, make="Tesla X", district=None, price_min=None,
                                               price_max=None, q="")
    assert asked[0].endswith("/tesla-x/") and asked[1].endswith("?q=Tesla+X")
    assert listings and complete


async def test_telegram_search_keeps_partial_results_and_backs_off(tmp_path, monkeypatch):
    from autocy.sources.base import Context

    db = DB(tmp_path / "t.db")
    for h in ("fast", "slow", "busy"):
        db.add_channel("telegram", h, h, "channel")
    ctx = Context(db=db, monid=None)
    monkeypatch.setattr(telegram, "account_ready", lambda: False)

    class FloodWaitError(Exception):
        seconds = 300

    async def fake_preview(http, handle, term):
        import asyncio

        if handle == "slow":
            await asyncio.sleep(10)
        if handle == "busy":
            await asyncio.sleep(0.1)
            raise FloodWaitError()
        return [Listing(source="telegram", source_id=f"{handle}/1", url="u", title="BMW 320d", make="BMW")]

    monkeypatch.setattr(telegram, "_search_preview", fake_preview)
    res = await telegram.search(ctx, ["BMW"], timeout=0.5, concurrency=3)
    assert [l.source_id for l in res] == ["fast/1"]  # the slow channel is cut off, the fast one kept
    assert db.get(telegram.COOLDOWN_KEY) > time.time() + 200
    assert await telegram.search(ctx, ["BMW"]) == []  # paused until the cooldown passes


async def test_bazaraki_skips_the_blocked_browser_for_a_while(tmp_path, monkeypatch):
    from autocy.sources import browser
    from autocy.sources.base import Context

    tries = []

    async def blocked(url, ready, timeout_s=45, give_up=None):
        tries.append(url)
        return None

    class Paid:
        async def fetch_html(self, url, **kw):
            return "<html>paid</html>"

    monkeypatch.setattr(browser, "fetch", blocked)
    ctx = Context(db=DB(tmp_path / "t.db"), monid=Paid())
    assert await bazaraki._fetch(ctx, "u1", True) == "<html>paid</html>"
    assert await bazaraki._fetch(ctx, "u2", True) == "<html>paid</html>"
    assert tries == ["u1"]  # the second page didn't wait on Cloudflare again


async def test_monid_without_a_key_says_so(monkeypatch, tmp_path):
    import pytest

    from autocy import monid

    monkeypatch.setattr(monid.config, "monid_key", "")
    monkeypatch.setattr(monid.config, "data_dir", tmp_path)
    m = monid.Monid()
    with pytest.raises(monid.MonidError, match="no Monid key"):
        await m.run("x", "/y")
    await m.close()


def test_marketplace_reads_a_make_fully_once_a_week(tmp_path, monkeypatch):
    import asyncio
    from autocy.db import DB
    from autocy.sources.base import Context

    calls = []

    async def fake_scrape(ctx, center, radius, pages, sweep=False, **kw):
        calls.append((pages, sweep, kw["use_account"]))
        return [], True

    monkeypatch.setattr(live.fb_marketplace, "scrape", fake_scrape)
    monkeypatch.setattr(live.facebook, "logged_in", lambda: True)
    ctx = Context(db=DB(tmp_path / "t.db"), monid=None)
    p = {"queries": [("BMW", "BMW")], "band": (None, None), "pages": 1}
    for _ in range(2):
        try:
            asyncio.run(live._marketplace(ctx, p))
        except RuntimeError:
            pass
    assert calls[0] == (live.FULL_PAGES, True, False)  # first: every page, through Monid not the account
    assert calls[1] == (live.FULL_PAGES, True, False)  # nothing found: try the full read again
    ctx.db.set("fbm_full:bmw:None-None", int(__import__("time").time()))
    calls.clear()
    try:
        asyncio.run(live._marketplace(ctx, p))
    except RuntimeError:
        pass
    assert calls == [(1, False, True)]  # within a week: only what's new, through the account


async def test_bazaraki_reads_many_pages_of_a_make_in_parallel(tmp_path, monkeypatch):
    import gzip
    from pathlib import Path
    from autocy.sources.base import Context

    page = gzip.decompress((Path(__file__).parent / "fixtures" / "bazaraki_list.html.gz").read_bytes()).decode()
    asked = []

    async def fake_fetch(ctx, url, use_browser):
        asked.append(url)
        return page

    monkeypatch.setattr(bazaraki, "_fetch", fake_fetch)
    ctx = Context(db=DB(tmp_path / "t.db"), monid=None)
    listings, _ = await bazaraki.search(ctx, False, 5, 3, make="BMW")
    assert len(asked) == 5 and "page=5" in " ".join(asked)
    assert len(listings) >= 60


def test_marketplace_search_only_follows_slices_that_match():
    from autocy.models import Listing
    from autocy.sources.fb_marketplace import _match_share

    bmw = [Listing(source="fb_marketplace", source_id=str(i), url="u", title="BMW 320d 2015") for i in range(3)]
    other = [Listing(source="fb_marketplace", source_id=str(i), url="u", title="Toyota Yaris") for i in range(7)]
    assert _match_share(bmw + other, "BMW") == 0.3 and _match_share(bmw, "bmw") == 1.0
    assert "exact=true" in live.fb_marketplace.feed_url("limassol", 200, (None, None), "BMW")
