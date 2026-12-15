"""Free page fetching with a stealth Chromium (patchright). Returns None when blocked."""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Callable, Optional

from ..config import config

log = logging.getLogger("autocy")

_pw = None
_ctx = None
_users = 0
last_ok = True


async def _context():
    global _pw, _ctx
    if _ctx is None:
        from patchright.async_api import async_playwright

        _pw = await async_playwright().start()
        _ctx = await _pw.chromium.launch_persistent_context(
            user_data_dir=str(config.data_dir / "browser-profile"),
            channel="chromium",
            headless=True,
            no_viewport=True,
            locale="en-US",
            timezone_id="Asia/Nicosia",
        )
    return _ctx


async def fetch(url: str, ready: Callable[[str], bool], timeout_s: int = 45,
                give_up: Callable[[str], bool] = lambda page_url: False) -> Optional[str]:
    """Load `url`, wait out a Cloudflare check, and return the HTML once `ready(html)` holds.

    `give_up(page_url)` ends the wait early, e.g. when the site redirected to its login page."""
    global last_ok
    page = None
    try:
        ctx = await _context()
        page = await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_s * 1000)
        for _ in range(timeout_s // 3):
            if give_up(page.url):
                log.info("browser: %s redirected to %s", url, page.url[:80])
                break
            html = await page.content()
            if ready(html):
                last_ok = True
                return html
            await asyncio.sleep(3)
        log.info("browser: %s never became ready (title %r)", url, await page.title())
    except Exception as e:  # browser missing, navigation error, ...
        log.info("browser: %s failed: %s", url, e)
    finally:
        if page:
            await page.close()
    last_ok = False
    return None


@asynccontextmanager
async def session():
    """Keep the browser open while a scrape run or a live search uses it; close it when the last one ends."""
    global _users
    _users += 1
    try:
        yield
    finally:
        _users -= 1
        if _users == 0:
            await close()


async def close() -> None:
    global _pw, _ctx
    if _ctx:
        await _ctx.close()
    if _pw:
        await _pw.stop()
    _pw = _ctx = None
