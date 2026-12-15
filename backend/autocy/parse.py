"""Extract structured car fields from free text (titles, social posts)."""

import re
from typing import Optional

from . import vocab
from .models import Listing

_YEAR = re.compile(r"(?<![\d.,])(19[89]\d|20[0-3]\d)(?![\d.,]*\s*(?:km|χλμ|км|cc|€|eur))", re.I)
_CURRENCY = r"(?:€|eur(?:o|os)?\b|ευρώ|ευρω|евро)"
_NUM = r"\d{1,3}(?:[., \u00a0]\d{3})+|\d+(?:[.,]\d+)?"
_PRICE_PATTERNS = [
    re.compile(rf"💰\s*[:\-]?\s*{_CURRENCY}?\s*({_NUM})\s*(k(?![a-z])|χιλ)?", re.I),
    re.compile(rf"{_CURRENCY}\s*({_NUM})\s*(k(?![a-z])|χιλ)?", re.I),
    re.compile(rf"({_NUM})\s*(k(?![a-z])|χιλ)?\s*{_CURRENCY}", re.I),
    re.compile(rf"(?:price|τιμή|τιμη|цена|asking)\s*[:\-]?\s*({_NUM})\s*(k(?![a-z])|χιλ)?", re.I),
]
_KM = re.compile(rf"({_NUM})\s*(k|χιλ|тыс\.?|т\.)?\s*(?:km|kms|χλμ|χιλιόμετρα|χιλιομετρα|км|miles)\b", re.I)
_KM_LABEL = re.compile(rf"(?:mileage|χιλιόμετρα|χιλιομετρα|пробег)\s*[:\-]?\s*({_NUM})\s*(k|χιλ|тыс)?", re.I)
_ENGINE_L = re.compile(r"(?<![\d.])([0-6][.,]\d)\s*(?:l\b|lt\b|litre|liter|tsi|tfsi|tdi|vvt|d4d|t\b|turbo|hybrid|petrol|diesel|cc)?", re.I)
_ENGINE_RU = re.compile(r"(?<![\d.,])([1-6](?:[.,]\d)?)\s*л\b", re.I)
_ENGINE_CC = re.compile(r"\b(\d{3,4})\s*(?:cc|κ\.?εκ|см3|куб)", re.I)
_PHONE = re.compile(r"(?:\+?357|00357)?\s*(?:9[4-79]|2[2-6])\d{6}\b")
_TYRE = re.compile(r"\b\d{3}\s*/\s*\d{2}\s*/?\s*r?\d{2}\b", re.I)


def _to_int(num: str, thousands: Optional[str]) -> Optional[int]:
    s = num.replace(" ", "")
    if thousands:
        s = s.replace(",", ".")
        try:
            return int(float(s) * 1000)
        except ValueError:
            return None
    # "9.500" / "9,500" are thousands separators; "9.5" alone is ambiguous -> treat as decimal.
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):
        s = re.sub(r"[.,]", "", s)
    else:
        s = s.replace(",", ".")
    try:
        return int(float(s))
    except ValueError:
        return None


def _contains(text: str, words: list[str]) -> bool:
    for w in words:
        w = w.lower()
        if w.startswith(" ") or w.endswith(" "):
            if w in f" {text} ":
                return True
        elif re.search(rf"(?<![\w]){re.escape(w)}(?![\w])", text):
            return True
    return False


def _first_key(text: str, table: dict[str, list[str]]) -> Optional[str]:
    for key, words in table.items():
        if _contains(text, [key.lower(), *words]):
            return key
    return None


def canonical_make(name: Optional[str]) -> Optional[str]:
    """'KIA' -> 'Kia', 'Mercedes' -> 'Mercedes-Benz'; unknown names are kept as given."""
    if not name:
        return None
    low = name.strip().lower()
    for make, aliases in vocab.MAKES.items():
        if low == make.lower() or low in aliases:
            return make
    return name.strip()


def find_make(text: str) -> tuple[Optional[str], int]:
    """Return (make, index after the match) for the earliest make mentioned."""
    best: tuple[int, int, Optional[str]] = (10**9, 0, None)
    for make, aliases in vocab.MAKES.items():
        for alias in [make.lower(), *aliases]:
            m = re.search(rf"(?<![\w]){re.escape(alias)}(?![\w])", text)
            if m and m.start() < best[0]:
                best = (m.start(), m.end(), make)
    if best[2] is None:
        # Distinctive model names written without the make ("Golf 7 TSI", "Yaris hybrid").
        for make, models in vocab.MODELS.items():
            for model in models:
                alnum = any(c.isdigit() for c in model) and any(c.isalpha() for c in model)
                if model.isdigit() or (len(model) < 4 and not alnum):
                    continue
                m = re.search(rf"(?<![\w]){re.escape(model)}(?![\w])", text)
                if m and m.start() < best[0]:
                    best = (m.start(), m.start(), make)
    return best[2], best[1]


def find_model(text: str, make: Optional[str], after: int) -> Optional[str]:
    if not make:
        return None
    window = text[after: after + 40] if after else text
    for model in vocab.MODELS.get(make, []):
        if re.search(rf"(?<![\w]){re.escape(model)}(?![\w])", window):
            return vocab.MODEL_DISPLAY.get(model, model.upper() if len(model) <= 3 else model.title())
    if after:
        m = re.match(r"\s*[-:]?\s*([a-z][a-z0-9\-]{1,14})", window)
        aliases = {make.lower(), *vocab.MAKES.get(make, [])}
        if (m and not _YEAR.fullmatch(m.group(1)) and m.group(1) not in aliases
                and m.group(1) not in {"for", "in", "the", "με", "на", "sale", "tou", "se", "me"}):
            return m.group(1).title()
    return None


def find_price(text: str) -> Optional[int]:
    for pat in _PRICE_PATTERNS:
        for m in pat.finditer(text):
            value = _to_int(m.group(1), m.group(2))
            if value and plausible_price(value):
                return value
    return None


def plausible_price(value: int) -> bool:
    """Reject placeholders like 1, 111111 or a phone number typed into the price box."""
    digits = str(value)
    return 300 <= value <= 400_000 and len(set(digits)) > 1


def find_mileage(text: str) -> Optional[int]:
    for pat in (_KM, _KM_LABEL):
        m = pat.search(text)
        if m:
            value = _to_int(m.group(1), m.group(2))
            if value is not None and value < 1000 and not m.group(2) and value > 0:
                value *= 1000  # "85 km" in a car post almost always means thousands
            if value is not None and value < 2_000_000:
                return value
    return None


def find_year(text: str) -> Optional[int]:
    years = [int(y) for y in _YEAR.findall(text)]
    return years[0] if years else None


def find_engine(text: str) -> Optional[float]:
    m = _ENGINE_CC.search(text)
    if m:
        cc = int(m.group(1))
        if 600 <= cc <= 7000:
            return round(cc / 1000, 1)
    for m in _ENGINE_RU.finditer(text):
        v = float(m.group(1).replace(",", "."))
        if 0.6 <= v <= 6.9:
            return v
    for m in _ENGINE_L.finditer(text):
        v = float(m.group(1).replace(",", "."))
        if 0.6 <= v <= 6.9:
            return v
    return None


def find_district(text: str) -> Optional[str]:
    return _first_key(text, vocab.DISTRICTS)


_TURKISH = re.compile(r"[ıİşŞğĞ]")
_GREEK = re.compile(r"[\u0370-\u03ff]")


def is_north(text: str) -> bool:
    if _GREEK.search(text):
        return False
    return bool(_TURKISH.search(text)) or _contains(text.lower(), vocab.NORTH)


_SOLD = re.compile(r"(?<!\w)(sold|продан[оа]?|πουλήθηκε|πουληθηκε|πωλήθηκε|πωληθηκε)(?!\w)(?!\s+(?:as|by|with|for|in|to)\b)",
                   re.I)


def is_sold(text: str) -> bool:
    """A post edited to say the car is sold ("SOLD", "продано", "πουλήθηκε")."""
    return bool(_SOLD.search(text))


def is_car_for_sale(text: str) -> bool:
    t = text.lower()
    if _contains(t, vocab.NOT_FOR_SALE) or _contains(t, vocab.PARTS) or _TYRE.search(t):
        return False
    make, _ = find_make(t)
    return bool(make) or (find_year(t) is not None and find_price(t) is not None)


def enrich(listing: Listing) -> Listing:
    """Fill any empty fields of a listing from its title and description."""
    text = f"{listing.title}\n{listing.description}".lower()
    if not listing.make:
        listing.make, after = find_make(text)
        if not listing.model:
            listing.model = find_model(text, listing.make, after)
    elif not listing.model:
        _, after = find_make(text)
        listing.model = find_model(text, listing.make, after)
    listing.year = listing.year or find_year(text)
    listing.price = listing.price or find_price(text)
    listing.mileage_km = listing.mileage_km or find_mileage(text)
    listing.engine_l = listing.engine_l or find_engine(text)
    listing.fuel = listing.fuel or _first_key(text, vocab.FUEL)
    listing.gearbox = listing.gearbox or _first_key(text, vocab.GEARBOX)
    listing.body = listing.body or _first_key(text, vocab.BODY)
    listing.color = listing.color or _first_key(text, vocab.COLOR)
    listing.drivetrain = listing.drivetrain or _first_key(text, vocab.DRIVETRAIN)
    listing.district = listing.district or find_district(f"{(listing.location or '').lower()}\n{text}")
    return listing


def find_phone(text: str) -> Optional[str]:
    m = _PHONE.search(text)
    return m.group(0).strip() if m else None
