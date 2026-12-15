"""SQLite storage: current listings, price history, saved listings, discovered channels, runs."""

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from .models import Listing

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price INTEGER, make TEXT, model TEXT, year INTEGER, mileage_km INTEGER, engine_l REAL,
    fuel TEXT, gearbox TEXT, body TEXT, color TEXT, drivetrain TEXT, district TEXT, location TEXT,
    images TEXT NOT NULL DEFAULT '[]',
    seller TEXT, channel TEXT, posted_at INTEGER,
    status TEXT NOT NULL DEFAULT 'active',
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    fingerprint TEXT,
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS listings_seen ON listings (last_seen);
CREATE INDEX IF NOT EXISTS listings_make ON listings (make, model);
CREATE INDEX IF NOT EXISTS listings_fp ON listings (fingerprint);

CREATE TABLE IF NOT EXISTS price_history (
    listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
    price INTEGER NOT NULL,
    seen_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS price_history_listing ON price_history (listing_id);

CREATE TABLE IF NOT EXISTS saved (
    listing_id INTEGER PRIMARY KEY REFERENCES listings(id) ON DELETE CASCADE,
    saved_at INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS channels (
    platform TEXT NOT NULL,          -- telegram | fb_group | fb_page | instagram
    handle TEXT NOT NULL,            -- username, group url, hashtag ...
    title TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',   -- channel | group | hashtag | profile | page
    enabled INTEGER NOT NULL DEFAULT 1,
    discovered_at INTEGER NOT NULL,
    last_checked INTEGER,
    cursor TEXT,                     -- last message id / timestamp seen
    hits INTEGER NOT NULL DEFAULT 0, -- car listings found so far
    checks INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (platform, handle)
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    trigger TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    summary TEXT NOT NULL DEFAULT '{}',
    cost_usd REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

FIELDS = ["url", "title", "description", "price", "make", "model", "year", "mileage_km", "engine_l", "fuel",
          "gearbox", "body", "color", "drivetrain", "district", "location", "images", "seller", "channel",
          "posted_at", "status"]
MULTI_FILTERS = ["make", "model", "fuel", "gearbox", "body", "color", "drivetrain", "district", "source"]
RANGE_FILTERS = {"year": "year", "price": "price", "km": "mileage_km", "engine": "engine_l"}
SORTS = {
    "newest": "COALESCE(posted_at, first_seen) DESC",
    "price_asc": "price IS NULL, price ASC",
    "price_desc": "price IS NULL, price DESC",
    "km_asc": "mileage_km IS NULL, mileage_km ASC",
    "year_desc": "year IS NULL, year DESC",
}


FIRST_PRICE = ("(SELECT price FROM price_history p WHERE p.listing_id = listings.id "
               "ORDER BY seen_at LIMIT 1) AS first_price")


def fingerprint(l: Listing) -> Optional[str]:
    """Key used to spot the same car posted on several sources."""
    if not (l.make and l.model and l.year and l.price):
        return None
    km = round(l.mileage_km / 5000) if l.mileage_km else "?"
    return f"{l.make}|{l.model}|{l.year}|{round(l.price / 250)}|{km}".lower()


class DB:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, tuple(params))
            self.conn.commit()
            return cur

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    # --- key/value -------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        rows = self.query("SELECT value FROM kv WHERE key = ?", [key])
        return json.loads(rows[0]["value"]) if rows else default

    def set(self, key: str, value: Any) -> None:
        self.execute("INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     [key, json.dumps(value)])

    # --- listings --------------------------------------------------------
    def upsert(self, l: Listing, now: Optional[int] = None) -> str:
        """Insert or update a listing. Returns 'new', 'price', 'status' or 'same'."""
        now = now or int(time.time())
        values = l.to_dict()
        values["images"] = json.dumps(values["images"][:20])
        rows = self.query("SELECT * FROM listings WHERE source = ? AND source_id = ?", [l.source, l.source_id])
        if not rows:
            cur = self.execute(
                f"INSERT INTO listings (source, source_id, {', '.join(FIELDS)}, first_seen, last_seen, fingerprint) "
                f"VALUES (?, ?, {', '.join('?' * len(FIELDS))}, ?, ?, ?)",
                [l.source, l.source_id, *[values[f] for f in FIELDS], now, now, fingerprint(l)])
            if l.price:
                self.execute("INSERT INTO price_history (listing_id, price, seen_at) VALUES (?, ?, ?)",
                             [cur.lastrowid, l.price, now])
            return "new"

        old = rows[0]
        # Never replace known values with unknowns from a thinner view of the same listing.
        merged = {f: values[f] if values[f] not in (None, "", "[]") else old[f] for f in FIELDS}
        result = "same"
        if l.price and old["price"] and l.price != old["price"]:
            self.execute("INSERT INTO price_history (listing_id, price, seen_at) VALUES (?, ?, ?)",
                         [old["id"], l.price, now])
            result = "price"
        elif merged["status"] != old["status"]:
            result = "status"
        merged_listing = Listing(source=l.source, source_id=l.source_id,
                                 **{**merged, "images": json.loads(merged["images"])})
        self.execute(
            f"UPDATE listings SET {', '.join(f'{f} = ?' for f in FIELDS)}, last_seen = ?, fingerprint = ? WHERE id = ?",
            [*[merged[f] for f in FIELDS], now, fingerprint(merged_listing), old["id"]])
        return result

    def set_status(self, listing_id: int, status: str) -> None:
        self.execute("UPDATE listings SET status = ? WHERE id = ?", [status, listing_id])

    def mark_unseen(self, source: str, before: int, seen: int) -> int:
        """After a complete sweep: anything of `source` not seen since `before` is gone (sold or deleted).

        Refuses when the sweep saw far fewer listings than are currently active (a sign it went wrong).
        """
        active = self.query("SELECT COUNT(*) AS n FROM listings WHERE source = ? AND status IN ('active', 'pending')",
                            [source])[0]["n"]
        if active and seen < active * 0.7:
            return -1
        return self.execute("UPDATE listings SET status = 'removed' WHERE source = ? AND last_seen < ? "
                            "AND status IN ('active', 'pending')", [source, before]).rowcount

    def mark_gone(self, source: str, seen_ids: list[str], since: int, before: int, make: Optional[str] = None) -> int:
        """After a live search read every result posted since `since`: cached ones that weren't there are gone.

        Only listings stored before the search started (`before`) count, and nothing is marked if it would be more
        than a fifth of what the search saw (a sign the search went wrong).
        """
        where = "source = ? AND status IN ('active', 'pending') AND posted_at >= ? AND first_seen < ?"
        params: list[Any] = [source, since, before]
        if make:
            where += " AND make = ?"
            params.append(make)
        gone = [r["id"] for r in self.query(f"SELECT id, source_id FROM listings WHERE {where}", params)
                if r["source_id"] not in set(seen_ids)]
        if not gone or len(gone) > max(2, len(seen_ids) // 5):
            return 0
        return self.execute(f"UPDATE listings SET status = 'removed' WHERE id IN ({', '.join('?' * len(gone))})",
                            gone).rowcount

    def expire_social(self, max_age_days: int) -> int:
        """Social posts can't be re-checked cheaply; after a while assume the car is gone."""
        cutoff = int(time.time()) - max_age_days * 86400
        return self.execute("UPDATE listings SET status = 'expired' WHERE source IN ('telegram', 'fb_groups', "
                            "'instagram') AND status = 'active' AND COALESCE(posted_at, first_seen) < ? "
                            "AND id NOT IN (SELECT listing_id FROM saved)", [cutoff]).rowcount

    def purge(self) -> int:
        """Delete listings that are long gone, unless saved."""
        now = int(time.time())
        cur = self.execute("DELETE FROM listings WHERE id NOT IN (SELECT listing_id FROM saved) AND ("
                           "(status IN ('removed', 'expired', 'sold') AND last_seen < ?) OR last_seen < ?)",
                           [now - 14 * 86400, now - 120 * 86400])
        return cur.rowcount

    def search(self, f: dict[str, Any]) -> dict[str, Any]:
        where, params = ["1 = 1"], []
        include_unknown = bool(f.get("include_unknown", True))
        statuses = f.get("status")
        if statuses:
            where.append(f"status IN ({', '.join('?' * len(statuses))})")
            params += statuses
        else:  # current listings, plus ones that sold in the last two weeks (shown with a sold tag)
            where.append("(status IN ('active', 'pending') OR (status = 'sold' AND last_seen > ?))")
            params.append(int(time.time()) - 14 * 86400)
        for key in MULTI_FILTERS:
            values = [v for v in (f.get(key) or []) if v]
            if values:
                cond = f"{key} IN ({', '.join('?' * len(values))})"
                if include_unknown and key not in ("source", "make", "model"):
                    cond = f"({cond} OR {key} IS NULL)"
                where.append(cond)
                params += values
        for key, col in RANGE_FILTERS.items():
            for bound, op in (("min", ">="), ("max", "<=")):
                v = f.get(f"{key}_{bound}")
                if v not in (None, ""):
                    cond = f"{col} {op} ?"
                    if include_unknown:
                        cond = f"({cond} OR {col} IS NULL)"
                    where.append(cond)
                    params.append(v)
        q = (f.get("q") or "").strip()
        if q:
            for word in q.split():
                where.append("(title LIKE ? OR description LIKE ? OR make LIKE ? OR model LIKE ?)")
                params += [f"%{word}%"] * 4
        if f.get("saved_only"):
            where.append("id IN (SELECT listing_id FROM saved)")
        order = SORTS.get(f.get("sort") or "newest", SORTS["newest"])
        limit = min(int(f.get("limit") or 40), 200)
        offset = int(f.get("offset") or 0)
        sql_where = " AND ".join(where)
        total = self.query(f"SELECT COUNT(*) AS n FROM listings WHERE {sql_where}", params)[0]["n"]
        rows = self.query(f"SELECT *, {FIRST_PRICE} FROM listings WHERE {sql_where} ORDER BY {order} LIMIT ? OFFSET ?",
                          [*params, limit, offset])
        return {"total": total, "items": [self.row_to_dict(r) for r in rows]}

    def row_to_dict(self, r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d["images"] = json.loads(d["images"] or "[]")
        d["saved"] = bool(self.query("SELECT 1 FROM saved WHERE listing_id = ?", [d["id"]]))
        return d

    def listing(self, listing_id: int) -> Optional[dict[str, Any]]:
        rows = self.query("SELECT * FROM listings WHERE id = ?", [listing_id])
        if not rows:
            return None
        d = self.row_to_dict(rows[0])
        d["price_history"] = [dict(r) for r in self.query(
            "SELECT price, seen_at FROM price_history WHERE listing_id = ? ORDER BY seen_at", [listing_id])]
        d["also_on"] = [dict(r) for r in self.query(
            "SELECT id, source, url, price FROM listings WHERE fingerprint = ? AND id != ? AND fingerprint IS NOT NULL",
            [d["fingerprint"], listing_id])] if d["fingerprint"] else []
        return d

    def facets(self) -> dict[str, Any]:
        live = "status IN ('active', 'pending')"
        makes = self.query(f"SELECT make, COUNT(*) AS n FROM listings WHERE {live} AND make IS NOT NULL "
                           "GROUP BY make ORDER BY make")
        models = self.query(f"SELECT make, model, COUNT(*) AS n FROM listings WHERE {live} AND model IS NOT NULL "
                            "GROUP BY make, model ORDER BY make, model")
        out: dict[str, Any] = {"makes": [{"name": r["make"], "count": r["n"]} for r in makes], "models": {}}
        for r in models:
            out["models"].setdefault(r["make"], []).append({"name": r["model"], "count": r["n"]})
        for col in ["fuel", "gearbox", "body", "color", "drivetrain", "district", "source"]:
            out[col] = [r[col] for r in self.query(
                f"SELECT DISTINCT {col} FROM listings WHERE {live} AND {col} IS NOT NULL ORDER BY {col}")]
        out["total"] = self.query(f"SELECT COUNT(*) AS n FROM listings WHERE {live}")[0]["n"]
        return out

    # --- saved -----------------------------------------------------------
    def save(self, listing_id: int, saved: bool) -> None:
        if saved:
            self.execute("INSERT OR IGNORE INTO saved (listing_id, saved_at) VALUES (?, ?)",
                         [listing_id, int(time.time())])
        else:
            self.execute("DELETE FROM saved WHERE listing_id = ?", [listing_id])

    def saved_listings(self) -> list[dict[str, Any]]:
        rows = self.query("SELECT listings.*, s.saved_at, " + FIRST_PRICE + " FROM listings "
                          "JOIN saved s ON s.listing_id = listings.id ORDER BY s.saved_at DESC")
        out = []
        for r in rows:
            d = self.row_to_dict(r)
            d["price_history"] = [dict(p) for p in self.query(
                "SELECT price, seen_at FROM price_history WHERE listing_id = ? ORDER BY seen_at", [d["id"]])]
            out.append(d)
        return out

    # --- channels --------------------------------------------------------
    def add_channel(self, platform: str, handle: str, title: str = "", kind: str = "") -> bool:
        cur = self.execute("INSERT OR IGNORE INTO channels (platform, handle, title, kind, discovered_at) "
                           "VALUES (?, ?, ?, ?, ?)", [platform, handle, title, kind, int(time.time())])
        return cur.rowcount > 0

    def channels(self, platform: Optional[str] = None, enabled_only: bool = True) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM channels WHERE 1 = 1", []
        if platform:
            sql += " AND platform = ?"
            params.append(platform)
        if enabled_only:
            sql += " AND enabled = 1"
        return [dict(r) for r in self.query(sql + " ORDER BY hits DESC, discovered_at", params)]

    def update_channel(self, platform: str, handle: str, **fields: Any) -> None:
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.execute(f"UPDATE channels SET {sets} WHERE platform = ? AND handle = ?",
                     [*fields.values(), platform, handle])

    def prune_channels(self, min_checks: int = 3) -> int:
        """Switch off sources that never produced a car listing."""
        return self.execute("UPDATE channels SET enabled = 0 WHERE enabled = 1 AND hits = 0 AND checks >= ?",
                            [min_checks]).rowcount

    # --- runs ------------------------------------------------------------
    def start_run(self, trigger: str) -> int:
        return self.execute("INSERT INTO runs (started_at, trigger) VALUES (?, ?)",
                            [int(time.time()), trigger]).lastrowid

    def finish_run(self, run_id: int, status: str, summary: dict[str, Any], cost: float) -> None:
        self.execute("UPDATE runs SET finished_at = ?, status = ?, summary = ?, cost_usd = ? WHERE id = ?",
                     [int(time.time()), status, json.dumps(summary), cost, run_id])

    def runs(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.query("SELECT * FROM runs WHERE trigger != 'live' ORDER BY id DESC LIMIT ?", [limit])
        return [{**dict(r), "summary": json.loads(r["summary"])} for r in rows]
