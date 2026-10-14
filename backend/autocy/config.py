"""Settings from environment variables (see deploy/autocy.env.example)."""

import os
from dataclasses import dataclass, field
from pathlib import Path


def _list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


@dataclass
class Config:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("AUTOCY_DATA", "./data")))
    app_password: str = field(default_factory=lambda: os.environ.get("AUTOCY_PASSWORD", ""))
    secret: str = field(default_factory=lambda: os.environ.get("AUTOCY_SECRET", "dev-secret"))
    monid_key: str = field(default_factory=lambda: os.environ.get("MONID_API_KEY", ""))
    monid_url: str = field(default_factory=lambda: os.environ.get("MONID_URL", "https://api.monid.ai"))
    # Optional cap on Monid spend per scrape run, in USD. Unset = no cap (spend is still tracked).
    monid_budget: float | None = field(default_factory=lambda: float(os.environ["AUTOCY_MONID_BUDGET"])
                                       if os.environ.get("AUTOCY_MONID_BUDGET") else None)
    telegram_api_id: int = field(default_factory=lambda: int(os.environ.get("TELEGRAM_API_ID", "0") or 0))
    telegram_api_hash: str = field(default_factory=lambda: os.environ.get("TELEGRAM_API_HASH", ""))
    sources: list[str] = field(default_factory=lambda: _list(
        "AUTOCY_SOURCES", "bazaraki,fb_marketplace,telegram,instagram,fb_groups"))
    # Marketplace: one island-wide feed (centre + radius in km), split into price bands when busy.
    marketplace_center: str = field(default_factory=lambda: os.environ.get("AUTOCY_FB_CENTER", "limassol"))
    marketplace_radius_km: int = field(default_factory=lambda: int(os.environ.get("AUTOCY_FB_RADIUS", "200")))
    marketplace_max_pages: int = field(default_factory=lambda: int(os.environ.get("AUTOCY_FB_MAX_PAGES", "24")))
    # Bazaraki: try a free stealth browser first, then pay Monid if Cloudflare blocks it.
    bazaraki_browser: bool = field(default_factory=lambda: os.environ.get("AUTOCY_BAZARAKI_BROWSER", "1") == "1")
    bazaraki_max_pages: int = field(default_factory=lambda: int(os.environ.get("AUTOCY_BAZARAKI_PAGES", "5")))
    # Scheduled runs, Cyprus local time, e.g. "09:00,13:00,19:00". Empty = manual only.
    schedule: list[str] = field(default_factory=lambda: _list("AUTOCY_SCHEDULE", "09:00,14:00,20:00"))
    ca_bundle: str | None = field(default_factory=lambda: os.environ.get("SSL_CERT_FILE") or None)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "autocy.db"

    @property
    def telegram_session(self) -> Path:
        return self.data_dir / "telegram.session"


config = Config()
