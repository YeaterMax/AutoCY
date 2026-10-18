import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional

from ..db import DB
from ..monid import Monid

log = logging.getLogger("autocy")


@dataclass
class Context:
    db: DB
    monid: Monid
    notes: list[str] = field(default_factory=list)
    # source -> (sweep start time, completed?) for sources that did a full sweep this run
    sweeps: dict[str, tuple[int, bool]] = field(default_factory=dict)

    def known(self, source: str, source_id: str) -> bool:
        return bool(self.db.query("SELECT 1 FROM listings WHERE source = ? AND source_id = ?", [source, source_id]))

    def note(self, msg: str) -> None:
        log.info(msg)
        self.notes.append(msg)


def iter_json_objects(text: str, marker: str) -> Iterator[Any]:
    """Yield the JSON value that starts right after each occurrence of `marker` in `text`."""
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        i = text.find(marker, pos)
        if i < 0:
            return
        start = i + len(marker)
        try:
            value, end = decoder.raw_decode(text, start)
        except ValueError:
            pos = start
            continue
        yield value
        pos = end


_AGO = re.compile(r"(\d+)\s*(minute|min|hour|day|week|month)s?\s*ago", re.I)


def relative_time(text: Optional[str], now: Optional[int] = None) -> Optional[int]:
    """Turn '10 minutes ago' / 'Yesterday 14:05' / 'Today' into unix seconds (approximate)."""
    if not text:
        return None
    now = now or int(time.time())
    m = _AGO.search(text)
    if m:
        unit = {"minute": 60, "min": 60, "hour": 3600, "day": 86400, "week": 604800, "month": 2592000}[m.group(2).lower()]
        return now - int(m.group(1)) * unit
    t = text.lower()
    if "yesterday" in t:
        return now - 86400
    if "today" in t or "just now" in t:
        return now
    return None
