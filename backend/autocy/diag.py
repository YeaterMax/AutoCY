"""Recent log lines kept in memory, so problems can be read from the app (no shell needed).

Emails and phone numbers are blanked out because /api/diag can be read without the app password.
"""

import logging
import re
from collections import deque
from datetime import datetime, timezone

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\+?\d[\d \-]{7,}\d")
_SECRETISH = re.compile(r"(?i)(password|passwd|api_hash|api_key|token|secret|cookie)\S*[=:]\s*\S+")

LINES: deque[str] = deque(maxlen=400)


def scrub(text: str) -> str:
    text = _SECRETISH.sub(lambda m: m.group(1) + "=…", text)
    text = _EMAIL.sub("<email>", text)
    return _PHONE.sub("<number>", text)


class _Ring(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.name.startswith(("httpx", "httpcore", "uvicorn.access")) and record.levelno < logging.WARNING:
                return
            msg = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                msg += f" | {type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
            ts = datetime.fromtimestamp(record.created, timezone.utc).strftime("%m-%d %H:%M:%S")
            LINES.append(scrub(f"{ts} {record.levelname[0]} {record.name}: {msg}")[:600])
        except Exception:  # never let logging break the app
            pass


_handler = _Ring(level=logging.INFO)


def install() -> None:
    root = logging.getLogger()
    if _handler not in root.handlers:
        root.addHandler(_handler)
    if root.level > logging.INFO or root.level == logging.NOTSET:
        root.setLevel(logging.INFO)
