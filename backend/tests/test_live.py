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
    assert "&query=BMW%20X5" in url and "minPrice=5000" in url and "maxPrice=10000" in url


def test_plan_asks_each_platform_for_the_filters():
    p = live.plan({"make": ["BMW"], "model": ["X5"], "price_max": 20000.0, "q": ""}, [])
    assert p["bazaraki"]["searches"][0]["make"] == "BMW" and p["bazaraki"]["searches"][0]["price_max"] == 20000
    assert p["fb_marketplace"]["queries"] == ["BMW X5"] and p["fb_marketplace"]["band"] == (None, 20000)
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


def test_mark_gone_only_within_the_searched_window(tmp_path):
    db = DB(tmp_path / "t.db")
    now = int(time.time())
    for i, posted in enumerate([now - 100, now - 200, now - 300, now - 99999]):
        db.upsert(Listing(source="bazaraki", source_id=str(i), url="u", title="t", make="BMW", posted_at=posted),
                  now=now - 3600)
    for i in range(4, 14):
        db.upsert(Listing(source="bazaraki", source_id=str(i), url="u", title="t", make="BMW", posted_at=now - 50))
    seen = [str(i) for i in range(4, 14)] + ["0"]
    # "1" and "2" were posted inside the window but are no longer listed; "3" is older than the window.
    assert db.mark_gone("bazaraki", seen, since=now - 500, before=now - 60, make="BMW") == 2
    status = {r["source_id"]: r["status"] for r in db.query("SELECT source_id, status FROM listings")}
    assert status["1"] == status["2"] == "removed" and status["0"] == status["3"] == "active"


def test_recently_sold_listings_show_with_their_tag(tmp_path):
    db = DB(tmp_path / "t.db")
    db.upsert(Listing(source="telegram", source_id="a/1", url="u", title="Yaris", status="sold"))
    db.upsert(Listing(source="telegram", source_id="a/2", url="u", title="Aqua"))
    db.upsert(Listing(source="bazaraki", source_id="3", url="u", title="Fit", status="removed"))
    assert sorted(i["status"] for i in db.search({})["items"]) == ["active", "sold"]


async def test_live_search_stores_results_and_reuses_recent_answers(tmp_path, monkeypatch):
    db = DB(tmp_path / "t.db")

    async def fake_bazaraki(ctx, use_browser, pages, **f):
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
