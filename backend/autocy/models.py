from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class Listing:
    source: str                     # e.g. "bazaraki", "fb_marketplace", "telegram"
    source_id: str                  # stable id within the source
    url: str
    title: str
    description: str = ""
    price: Optional[int] = None     # EUR
    make: Optional[str] = None
    model: Optional[str] = None
    year: Optional[int] = None
    mileage_km: Optional[int] = None
    engine_l: Optional[float] = None
    fuel: Optional[str] = None
    gearbox: Optional[str] = None
    body: Optional[str] = None
    color: Optional[str] = None
    drivetrain: Optional[str] = None
    district: Optional[str] = None
    location: Optional[str] = None  # free-form, as given by the source
    images: list[str] = field(default_factory=list)
    seller: Optional[str] = None
    channel: Optional[str] = None   # group / channel / account the post came from
    posted_at: Optional[int] = None  # unix seconds
    status: str = "active"          # active | sold | pending | removed

    def to_dict(self) -> dict:
        return asdict(self)
