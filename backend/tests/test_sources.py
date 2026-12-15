import gzip
from pathlib import Path

from autocy.sources import bazaraki, fb_marketplace

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return gzip.open(FIX / name, "rt", encoding="utf-8").read()


def test_bazaraki_list_page():
    listings = bazaraki.parse_page(load("bazaraki_list.html.gz"))
    assert len(listings) >= 60
    bmw = next(l for l in listings if l.source_id == "6780059")
    assert (bmw.make, bmw.model, bmw.year, bmw.price, bmw.mileage_km, bmw.gearbox, bmw.fuel, bmw.engine_l) == (
        "BMW", "8-Series", 2019, 55000, 59500, "Automatic", "Petrol", 4.4)
    assert bmw.district == "Limassol"
    assert bmw.url == "https://www.bazaraki.com/adv/6780059_bmw-8-series-4-4l-2019/"
    assert len(bmw.images) == 9
    with_make = [l for l in listings if l.make]
    assert len(with_make) == len(listings)


def test_bazaraki_detail_fallback_finds_advert_in_list_page():
    l = bazaraki.parse_detail(load("bazaraki_list.html.gz"), "6746570")
    assert l and l.price == 25900 and l.make == "Toyota"


def test_marketplace_page():
    html = load("fb_marketplace_nicosia.html.gz")
    listings = fb_marketplace.parse_page(html)
    # About half of this page is from the north or not a car; both are filtered out.
    assert len(listings) >= 8
    assert not any(l.title.startswith(("2005 nissan navara", "Kymco", "Chairs")) for l in listings)
    for l in listings:
        assert l.url.startswith("https://www.facebook.com/marketplace/item/")
        assert l.posted_at and l.status in ("active", "pending", "sold")
    assert sum(1 for l in listings if l.price) >= len(listings) * 0.7
    assert all(l.make or l.year for l in listings)
    x5 = next(l for l in listings if l.title.startswith("X5"))
    assert x5.price is None  # seller typed a phone number as the price; "€240" in the text is road tax


def test_telegram_preview_merges_album_photos():
    from autocy.sources import telegram

    posts = telegram.parse_preview(load("telegram_cypruscar_sale.html.gz"), "cypruscar_sale")
    listings = [l for p in posts if (l := telegram.message_to_listing(
        "cypruscar_sale", p["id"], p["text"], p["posted"], p["images"]))]
    assert len(listings) == 3
    audi = next(l for l in listings if l.make == "Audi")
    assert (audi.model, audi.year, audi.price, audi.mileage_km, audi.fuel, audi.gearbox, audi.body,
            audi.district, audi.drivetrain, audi.engine_l) == (
        "Q5", 2025, 59950, 7900, "Petrol", "Automatic", "SUV", "Larnaca", "4WD/AWD", 2.0)
    assert len(audi.images) == 10 and audi.url == "https://t.me/cypruscar_sale/86736"
    i5 = next(l for l in listings if l.model == "I5" or "i5" in l.title)
    assert i5.fuel == "Electric" and i5.body == "Estate" and i5.engine_l is None


def test_telegram_relevance():
    from autocy.sources import telegram

    assert telegram.looks_relevant("Cyprus Car – Sale", "cypruscar_sale")
    assert telegram.looks_relevant("Авто Кипр", "autoCyprusChat")
    assert not telegram.looks_relevant("SearchNorthCyprus cars", "Searchnorthcyprus")
    assert not telegram.looks_relevant("Cyprus news", "cyprusnews")


def test_fb_group_posts():
    import json
    from autocy.sources import social

    posts = json.load(gzip.open(FIX / "fb_group_sample.json.gz", "rt"))
    listings = [l for p in posts if (l := social.fb_post_to_listing(p))]
    assert len(listings) == 1  # the other two are empty link posts
    l = listings[0]
    assert (l.make, l.model, l.year, l.price, l.district, l.fuel) == ("Porsche", "Cayenne", 2024, 100000, "Paphos", "Petrol")
    assert l.mileage_km == 14340 and len(l.images) >= 3 and "permalink" in l.url


def test_instagram_promos_are_not_listings():
    import json
    from autocy.sources import social

    posts = json.load(gzip.open(FIX / "instagram_sample.json.gz", "rt"))
    assert [social.ig_post_to_listing(p) for p in posts] == [None, None, None]


def test_db_upsert_tracks_price_and_keeps_fields(tmp_path):
    from autocy.db import DB
    from autocy.models import Listing

    db = DB(tmp_path / "t.db")
    l = Listing(source="x", source_id="1", url="u", title="Toyota Yaris 2015", price=9000, make="Toyota",
                model="Yaris", year=2015, mileage_km=80000, fuel="Petrol")
    assert db.upsert(l, now=100) == "new"
    thin = Listing(source="x", source_id="1", url="u", title="Toyota Yaris 2015", price=8500)
    assert db.upsert(thin, now=200) == "price"
    item = db.listing(1)
    assert item["price"] == 8500 and item["fuel"] == "Petrol" and item["mileage_km"] == 80000
    assert [p["price"] for p in item["price_history"]] == [9000, 8500]
    res = db.search({"make": ["Toyota"], "price_max": 8600, "fuel": ["Diesel"], "include_unknown": True})
    assert res["total"] == 0
    res = db.search({"make": ["Toyota"], "price_max": 8600, "gearbox": ["Manual"], "include_unknown": True})
    assert res["total"] == 1  # gearbox unknown is kept when include_unknown
    res = db.search({"make": ["Toyota"], "gearbox": ["Manual"], "include_unknown": False})
    assert res["total"] == 0


def test_marketplace_island_feed_and_us_fallback():
    listings, times, cy = fb_marketplace.parse_feed(load("fb_marketplace_island.html.gz"))
    assert cy > 0.9 and len(times) == 24
    assert {"Nicosia", "Limassol", "Paphos", "Larnaca"} <= {l.district for l in listings}
    # An unknown town name makes Facebook show US listings; none may get through.
    listings, times, cy = fb_marketplace.parse_feed(load("fb_marketplace_us_fallback.html.gz"))
    assert listings == [] and cy < 0.1


def test_marketplace_price_band_split():
    assert fb_marketplace.split((None, None)) == fb_marketplace.BANDS
    assert fb_marketplace.split((6000, 9000)) == [(6000, 7500), (7500, 9000)]
    assert fb_marketplace.split((None, 2000)) == [(None, 1000), (1000, 2000)]
    assert fb_marketplace.split((35000, None)) == [(35000, 70000), (70000, None)]
    assert fb_marketplace.split((6000, 6800)) == []
    url = fb_marketplace.feed_url("limassol", 200, (6000, 9000))
    assert url.endswith("&radius=200&minPrice=6000&maxPrice=9000")


async def test_marketplace_splits_only_when_page_overflows(tmp_path, monkeypatch):
    from autocy.db import DB
    from autocy.sources.base import Context

    html = load("fb_marketplace_island.html.gz")
    fetched = []

    class FakeMonid:
        async def fetch_html(self, url, wait_ms=0):
            fetched.append(url)
            return html

    ctx = Context(db=DB(tmp_path / "t.db"), monid=FakeMonid())
    newest = max(fb_marketplace.parse_feed(html)[1])
    monkeypatch.setattr(fb_marketplace.time, "time", lambda: newest + 3600)
    # First visit: the page spans < 48h, so every band is checked (capped by max_pages).
    await fb_marketplace.scrape(ctx, "limassol", 200, max_pages=5)
    assert len(fetched) == 5 and "minPrice" not in fetched[0] and "maxPrice=2000" in fetched[1]
    # Next visit right after: the page reaches back past our last visit, so one page is enough.
    fetched.clear()
    monkeypatch.setattr(fb_marketplace.time, "time", lambda: 10**10)
    ctx.db.set("fbm_seen:limassol:200:None-None", 0)
    await fb_marketplace.scrape(ctx, "limassol", 200, max_pages=5)
    assert len(fetched) == 1


def test_bazaraki_total_count():
    assert bazaraki.total_count(load("bazaraki_list.html.gz")) == 12317


async def test_bazaraki_sweep_reads_every_page(tmp_path):
    from autocy.db import DB
    from autocy.sources.base import Context

    html = load("bazaraki_list.html.gz")
    pages = []

    class FakeMonid:
        async def fetch_html(self, url, wait_ms=0):
            pages.append(url)
            return html

    ctx = Context(db=DB(tmp_path / "t.db"), monid=FakeMonid())
    listings, complete = await bazaraki.sweep(ctx, use_browser=False, concurrency=5)
    assert len(pages) == 207  # 12317 ads / 60 per page, rounded up, plus one
    # The fake returns the same page every time, so the sweep sees far fewer ads than promised: not complete.
    assert not complete and listings


async def test_marketplace_sweep_splits_every_full_page(tmp_path):
    from autocy.db import DB
    from autocy.sources.base import Context

    html = load("fb_marketplace_island.html.gz")
    fetched = []

    class FakeMonid:
        async def fetch_html(self, url, wait_ms=0):
            fetched.append(url)
            return html  # always a full page, so the sweep keeps splitting until bands are too narrow

    ctx = Context(db=DB(tmp_path / "t.db"), monid=FakeMonid())
    listings, complete = await fb_marketplace.scrape(ctx, "limassol", 200, max_pages=60, sweep=True)
    assert len(fetched) == 60 and not complete  # page cap reached
    assert all("radius=200" in u for u in fetched)


async def test_marketplace_uses_free_browser_then_falls_back(tmp_path, monkeypatch):
    from autocy.db import DB
    from autocy.sources import browser
    from autocy.sources.base import Context

    html = load("fb_marketplace_island.html.gz")
    paid, free = [], []

    class FakeMonid:
        async def fetch_html(self, url, wait_ms=0):
            paid.append(url)
            return html

    async def works(url, ready, timeout_s=45, give_up=None):
        free.append(url)
        return html if ready(html) else None

    ctx = Context(db=DB(tmp_path / "t.db"), monid=FakeMonid())
    monkeypatch.setattr(browser, "fetch", works)
    await fb_marketplace.scrape(ctx, "limassol", 200, max_pages=4, sweep=True, use_browser=True)
    assert len(free) == 4 and not paid and ctx.db.get("browser_ok:fb_marketplace")

    async def blocked(url, ready, timeout_s=45, give_up=None):
        free.append(url)
        return None

    free.clear()
    monkeypatch.setattr(browser, "fetch", blocked)
    await fb_marketplace.scrape(ctx, "limassol", 200, max_pages=6, sweep=True, use_browser=True)
    assert len(free) == 3 and len(paid) == 6  # gives up on the browser after 3 failures
    assert ctx.db.get("browser_ok:fb_marketplace") is False


def test_monthly_limit_and_switched_off_sources(tmp_path, monkeypatch):
    from autocy import scrape
    from autocy.db import DB

    db = DB(tmp_path / "t.db")
    monkeypatch.setattr(scrape.config, "monthly_budget", 5.0)
    monkeypatch.setattr(scrape.config, "monid_budget", None)
    assert scrape.run_budget(db) == 5.0
    run = db.start_run("test")
    db.finish_run(run, "ok", {}, 3.5)
    assert abs(scrape.run_budget(db) - 1.5) < 1e-9
    db.set("settings", {"monthly_budget": 2.0, "sources_off": []})
    assert scrape.run_budget(db) == 0.0
    db.set("settings", {"monthly_budget": None, "sources_off": []})
    assert scrape.run_budget(db) is None
    assert scrape.settings(DB(tmp_path / "u.db"))["sources_off"] == ["fb_groups", "instagram"]
