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
