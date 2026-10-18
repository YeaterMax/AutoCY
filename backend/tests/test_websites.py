from autocy.sources import websites

DEALER_GRID = """
<html><body>
<nav><a href="/about/">About us</a><a href="/contact/">Contact</a></nav>
<div class="cars">
  <div class="car-card">
    <a href="/cars/toyota-aqua-2019-1234/"><img data-src="/img/aqua.jpg"></a>
    <h3 class="car-title"><a href="/cars/toyota-aqua-2019-1234/">Toyota Aqua Hybrid</a></h3>
    <ul><li>2019</li><li>54,000 km</li><li>Automatic</li><li>Hybrid</li></ul>
    <span class="price">€13,950</span>
  </div>
  <div class="car-card">
    <a href="/cars/bmw-320d-2017-88/"><img src="https://cdn.example.com/bmw.jpg"></a>
    <h3><a href="/cars/bmw-320d-2017-88/">BMW 320d M Sport</a></h3>
    <p>2017 · 98.000 km · Diesel · Manual · Limassol</p>
    <span class="price">€18.500</span>
  </div>
  <div class="car-card">
    <a href="/parts/brake-pads/">Brake pads for Toyota</a> <span>€40</span>
  </div>
</div>
<div class="pagination"><a href="/stock/page/2/">2</a><a rel="next" href="/stock/page/2/">Next</a></div>
<footer><a href="https://www.facebook.com/dealer">Facebook</a></footer>
</body></html>
"""

JSON_LD = """
<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@graph":[
 {"@type":"Car","name":"Mazda CX-5 2.2 Skyactiv-D","url":"https://dealer.cy/stock/mazda-cx5-1",
  "brand":{"@type":"Brand","name":"Mazda"},"model":"CX-5","vehicleModelDate":"2018",
  "mileageFromOdometer":{"@type":"QuantitativeValue","value":"76000","unitCode":"KMT"},
  "fuelType":"Diesel","vehicleTransmission":"Automatic","image":["https://dealer.cy/i/1.jpg"],
  "offers":{"@type":"Offer","price":"21900","priceCurrency":"EUR"}},
 {"@type":"Organization","name":"Dealer Ltd"}
]}
</script></head><body><h1>Our stock</h1></body></html>
"""


def test_cards_on_a_dealer_stock_page():
    listings = websites.parse_page(DEALER_GRID, "https://www.dealer.cy/stock/")
    by_make = {l.make: l for l in listings}
    assert set(by_make) == {"Toyota", "BMW"}  # the brake pads link is not a car
    aqua = by_make["Toyota"]
    assert (aqua.model, aqua.year, aqua.price, aqua.mileage_km, aqua.gearbox, aqua.fuel) == (
        "Aqua", 2019, 13950, 54000, "Automatic", "Hybrid")
    assert aqua.url == "https://www.dealer.cy/cars/toyota-aqua-2019-1234/"
    assert aqua.images == ["https://www.dealer.cy/img/aqua.jpg"] and aqua.channel == "dealer.cy"
    bmw = by_make["BMW"]
    assert (bmw.price, bmw.mileage_km, bmw.fuel, bmw.gearbox, bmw.district) == (18500, 98000, "Diesel", "Manual",
                                                                                "Limassol")


def test_pagination_links():
    assert websites.next_pages(DEALER_GRID, "https://www.dealer.cy/stock/", "dealer.cy") == [
        "https://www.dealer.cy/stock/page/2/"]


def test_json_ld_cars():
    [l] = websites.parse_page(JSON_LD, "https://dealer.cy/stock/")
    assert (l.make, l.model, l.year, l.price, l.mileage_km, l.fuel, l.gearbox) == (
        "Mazda", "CX-5", 2018, 21900, 76000, "Diesel", "Automatic")
    assert l.url == "https://dealer.cy/stock/mazda-cx5-1" and l.images == ["https://dealer.cy/i/1.jpg"]


async def test_crawl_follows_pages_and_marks_sold(tmp_path):
    import httpx

    from autocy.db import DB
    from autocy.sources.base import Context

    page2 = DEALER_GRID.replace("toyota-aqua-2019-1234", "honda-fit-2016-77").replace(
        "Toyota Aqua Hybrid", "Honda Fit").replace("bmw-320d-2017-88", "kia-rio-2015-5").replace(
        "BMW 320d M Sport", "Kia Rio 1.2").replace('/stock/page/2/', '/stock/')
    pages = {"/stock/": DEALER_GRID, "/stock/page/2/": page2}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=pages.get(request.url.path, "<html></html>"))

    db = DB(tmp_path / "t.db")
    db.add_channel("website", "https://www.dealer.cy/stock/", "", "dealer")
    ctx = Context(db=db, monid=None)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        found = await websites.crawl_site(http, ctx, db.channels("website")[0], max_pages=10)
        assert {l.make for l in found} == {"Toyota", "BMW", "Honda", "Kia"}
        for l in found:
            db.upsert(l)
        # Next time the BMW is gone from the dealer's stock: it gets marked removed.
        pages["/stock/"] = DEALER_GRID.replace("bmw-320d-2017-88", "gone").replace("BMW 320d M Sport", "")
        await websites.crawl_site(http, ctx, db.channels("website")[0], max_pages=10)
    statuses = {r["make"]: r["status"] for r in db.query("SELECT make, status FROM listings")}
    assert statuses == {"Toyota": "active", "BMW": "removed", "Honda": "active", "Kia": "active"}
