import pytest

from autocy import parse
from autocy.models import Listing


def enriched(title, description=""):
    return parse.enrich(Listing(source="t", source_id="1", url="", title=title, description=description))


def test_golf_post_with_phone():
    l = enriched("Golf 7 Tsi 2014 \n0035795119188")
    assert (l.make, l.model, l.year, l.fuel) == ("Volkswagen", "Golf", 2014, "Petrol")


def test_seat_leon_mileage_on_next_line():
    l = enriched("Seat Leon 2007\n113000km\nPezina")
    assert (l.make, l.model, l.year, l.mileage_km) == ("Seat", "Leon", 2007, 113000)


def test_price_in_title():
    l = enriched("Ford Fiesta 1.4 TDCi Turbo Diesel 2007 – €3,200")
    assert (l.make, l.model, l.year, l.price, l.engine_l, l.fuel) == ("Ford", "Fiesta", 2007, 3200, 1.4, "Diesel")


def test_k_mileage_and_greeklish():
    l = enriched("Q7 2014 me 214k km isos to ka8arotero stin kupro")
    assert (l.make, l.model, l.year, l.mileage_km) == ("Audi", "Q7", 2014, 214000)


def test_greek_post():
    l = enriched("ΠΩΛΕΙΤΑΙ TOYOTA YARIS HYBRID Z PACKAGE", "Τιμή: 12.900€ αυτόματο, Λεμεσός, 85.000 χλμ")
    assert (l.make, l.model, l.price, l.gearbox, l.district, l.mileage_km, l.fuel) == (
        "Toyota", "Yaris", 12900, "Automatic", "Limassol", 85000, "Hybrid")


def test_russian_post():
    l = enriched("Продаю Mazda CX-5 2018, автомат, дизель", "Цена 18 500 евро, пробег 90 тыс км, Ларнака")
    assert (l.make, l.model, l.year, l.price, l.gearbox, l.fuel, l.district, l.mileage_km) == (
        "Mazda", "CX-5", 2018, 18500, "Automatic", "Diesel", "Larnaca", 90000)


def test_price_with_k():
    assert parse.find_price("asking 9.5k euro") == 9500


@pytest.mark.parametrize("text", [
    "YOKOHAMA 235/75/15",
    "Mini motocross 50cc new Made in Germany",
    "Bicycle",
    "Toyota Yaris for rent daily",
    "Looking for a cheap Honda Fit",
])
def test_not_cars(text):
    assert not parse.is_car_for_sale(text)


@pytest.mark.parametrize("text", ["Honda Fit", "Lexus rx 300", "Mercedes GLC premium new model", "Bmw Z3"])
def test_cars(text):
    assert parse.is_car_for_sale(text)


def test_north_excluded():
    assert parse.is_north("Değirmenlik")
    assert not parse.is_north("Λάρνακα")


def test_k_inside_word_is_not_thousands():
    assert parse.find_price("X5 tou 2003 kupriako €240 kukloforia") is None
    assert parse.find_price("€9k") == 9000
