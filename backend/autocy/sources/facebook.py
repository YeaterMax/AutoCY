"""Facebook through a logged-in spare account in the server's browser: group feeds for free.

The login happens once, from the app (Sources → Connect Facebook): the server's browser fills in the login form,
asks the app for a security code if Facebook wants one, and keeps the session in data/facebook.json. The
password itself is never stored.

Group pages embed their posts as JSON (in the page and in the /api/graphql/ responses loaded while scrolling).
Rather than depend on Facebook's exact layout, posts are found by walking that JSON for story objects.
"""

import asyncio
import json
import logging
import random
import re
import time
from contextlib import asynccontextmanager
from typing import Any, Callable, Iterator, Optional

from .. import parse
from ..config import config
from ..models import Listing
from .base import Context
from .social import _sale_listing

log = logging.getLogger("autocy")

SOURCE = "fb_groups"
HOME = "https://www.facebook.com/"
LOGIN_URL = "https://www.facebook.com/login/"
_SCRIPT_JSON = re.compile(r'<script type="application/json"[^>]*>(.*?)</script>', re.S)
_GROUP_LINK = re.compile(r"facebook\.com/groups/([A-Za-z0-9_.\-]+)")


def state_path():
    return config.data_dir / "facebook.json"


def logged_in() -> bool:
    return state_path().exists()


# --- reading posts out of Facebook's JSON -------------------------------------

def json_blobs(text: str) -> Iterator[Any]:
    """JSON values in a page (<script type="application/json">) or a GraphQL response (one JSON per line)."""
    chunks = _SCRIPT_JSON.findall(text) if "<script" in text else text.removeprefix("for (;;);").splitlines()
    for chunk in chunks:
        chunk = chunk.strip()
        if chunk.startswith(("{", "[")):
            try:
                yield json.loads(chunk)
            except ValueError:
                continue


def _walk(obj: Any) -> Iterator[dict]:
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)


def _first(obj: Any, key: str, want=str) -> Any:
    for d in _walk(obj):
        v = d.get(key)
        if isinstance(v, want) and v:
            return v
    return None


def _story_text(story: dict) -> str:
    for d in _walk(story):
        msg = d.get("message")
        if isinstance(msg, dict) and isinstance(msg.get("text"), str) and msg["text"].strip():
            return msg["text"]
    return ""


def _images(story: dict) -> list[str]:
    out: list[str] = []
    for d in _walk(story):
        for key in ("photo_image", "image", "large_share_image"):
            v = d.get(key)
            uri = v.get("uri") if isinstance(v, dict) else None
            if isinstance(uri, str) and ("fbcdn" in uri or "scontent" in uri) and uri not in out:
                out.append(uri)
    return out[:12]


def extract_posts(blobs: list[Any]) -> list[dict]:
    """Posts found in Facebook's JSON: id, text, creation time, link, photos, author."""
    posts: dict[str, dict] = {}
    for blob in blobs:
        for d in _walk(blob):
            post_id = d.get("post_id")
            if not (isinstance(post_id, str) and post_id.isdigit()) or d.get("__typename") not in (None, "Story"):
                continue
            text = _story_text(d)
            if not text:
                continue
            url = next((u for u in (_first(d, "url"), _first(d, "permalink_url"))
                        if isinstance(u, str) and ("/posts/" in u or "/permalink/" in u)), None)
            created = _first(d, "creation_time", int)
            actor = next((x for x in d.get("actors") or [] if isinstance(x, dict)), None) or {}
            old = posts.get(post_id)
            # The same post appears several times (feed unit, nested story); keep the fullest view.
            if old is None or len(text) > len(old["text"]) or (not old["images"] and _images(d)):
                posts[post_id] = {"id": post_id, "text": text, "created": created or (old or {}).get("created"),
                                  "url": url or (old or {}).get("url"), "images": _images(d) or (old or {}).get(
                                      "images", []), "author": actor.get("name")}
    return list(posts.values())


def post_to_listing(group_url: str, group_title: str, p: dict) -> Optional[Listing]:
    url = p.get("url") or group_url.rstrip("/") + f"/posts/{p['id']}/"
    l = _sale_listing(SOURCE, p["id"], url, "", p["text"], images=p["images"], seller=p.get("author"),
                      channel=group_title or None, posted_at=p.get("created"))
    if l:
        l.status = "sold" if parse.is_sold(p["text"]) else "active"
    return l


def find_groups(blobs: list[Any]) -> list[tuple[str, str]]:
    """(url, name) of groups in search results."""
    out: dict[str, str] = {}
    for blob in blobs:
        for d in _walk(blob):
            if d.get("__typename") == "Group" and isinstance(d.get("name"), str):
                url = d.get("url") if isinstance(d.get("url"), str) else ""
                m = _GROUP_LINK.search(url)
                handle = m.group(1) if m else (str(d["id"]) if str(d.get("id") or "").isdigit() else None)
                if handle:
                    out.setdefault(f"https://www.facebook.com/groups/{handle}/", d["name"])
    return list(out.items())


# --- browser ----------------------------------------------------------------

class _Browser:
    """A browser with the saved Facebook session; saves refreshed cookies when closed."""

    def __init__(self, storage: Optional[str]):
        self.storage = storage
        self.pw = self.browser = self.ctx = None

    async def __aenter__(self):
        from patchright.async_api import async_playwright

        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(channel="chromium", headless=True)
        # Headless Chromium calls itself "HeadlessChrome"; present the same browser as a normal Chrome on Linux.
        major = (self.browser.version or "136").split(".")[0]
        ua = f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
        self.ctx = await self.browser.new_context(storage_state=self.storage, locale="en-US", user_agent=ua,
                                                  timezone_id="Asia/Nicosia", viewport={"width": 1280, "height": 900})
        return self

    async def save(self) -> None:
        path = state_path()
        await self.ctx.storage_state(path=str(path))
        path.chmod(0o600)

    async def has_session(self) -> bool:
        return any(c["name"] == "c_user" for c in await self.ctx.cookies(HOME))

    async def __aexit__(self, *exc):
        try:
            if self.storage and await self.has_session():
                await self.save()
        finally:
            await self.browser.close()
            await self.pw.stop()


_shared: Optional[_Browser] = None
_shared_lock = asyncio.Lock()
_users = 0


@asynccontextmanager
async def session():
    """Keep the logged-in browser open while a run or live search may use it; close it after the last one."""
    global _users, _shared
    _users += 1
    try:
        yield
    finally:
        _users -= 1
        if _users == 0 and _shared is not None:
            b, _shared = _shared, None
            await b.__aexit__(None, None, None)


async def _browser() -> _Browser:
    """The shared logged-in browser (one Chromium for groups, Marketplace and discovery)."""
    global _shared
    async with _shared_lock:
        if _shared is None:
            _shared = await _Browser(str(state_path())).__aenter__()
    return _shared


async def fetch_page(url: str, ready: Callable[[str], bool], timeout_s: int = 30) -> Optional[str]:
    """Load a page as the logged-in account (inside session()). None when not logged in or it never got ready."""
    if not logged_in():
        return None
    page = await (await _browser()).ctx.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        for _ in range(max(1, timeout_s // 3)):
            if "/login" in page.url or "checkpoint" in page.url:
                log.info("facebook: logged out (%s)", page.url[:80])
                state_path().unlink(missing_ok=True)
                return None
            html = await page.content()
            if ready(html):
                return html
            await asyncio.sleep(3)
        log.info("facebook: %s never became ready", url)
    except Exception as e:
        log.info("facebook: %s failed: %s", url, e)
    finally:
        await page.close()
    return None


async def _pause(lo: float = 2.0, hi: float = 5.0) -> None:
    await asyncio.sleep(random.uniform(lo, hi))


async def _read(page, url: str, scrolls: int, enough=lambda blobs: False) -> list[Any]:
    """Open `url`, scroll like a person and collect the JSON Facebook loads."""
    bodies: list[asyncio.Future] = []

    def on_response(r) -> None:
        if "/api/graphql" in r.url:
            bodies.append(asyncio.ensure_future(r.text()))

    page.on("response", on_response)
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await _pause(3, 6)
        if "/login" in page.url or "checkpoint" in page.url:
            raise LoggedOut(f"Facebook asked to log in again ({page.url[:80]})")
        blobs = list(json_blobs(await page.content()))
        for _ in range(scrolls):
            await page.mouse.wheel(0, random.randint(1800, 3200))
            await _pause(1.5, 4)
            for b in [b for b in bodies if b.done()]:
                bodies.remove(b)
                if not b.cancelled() and not b.exception():
                    blobs += list(json_blobs(b.result()))
            if enough(blobs):
                break
        return blobs
    finally:
        page.remove_listener("response", on_response)
        for b in bodies:
            b.cancel()


class LoggedOut(RuntimeError):
    pass


async def scrape_groups(ctx: Context, max_groups: int = 20) -> list[Listing]:
    """Read the newest posts of each enabled group (least recently read first)."""
    groups = sorted(ctx.db.channels("fb_group"), key=lambda g: g["last_checked"] or 0)[:max_groups]
    out: list[Listing] = []
    async with session():
        page = await (await _browser()).ctx.new_page()
        for g in groups:
            since = int(g["cursor"] or 0) or int(time.time() - config.backfill_days * 86400)
            url = g["handle"].rstrip("/") + "/?sorting_setting=CHRONOLOGICAL"

            def reached_old(blobs, since=since):
                times = [p["created"] for p in extract_posts(blobs) if p.get("created")]
                return bool(times) and min(times) < since

            try:
                blobs = await _read(page, url, scrolls=8 if g["cursor"] else 25, enough=reached_old)
            except LoggedOut as e:
                state_path().unlink(missing_ok=True)
                ctx.note(f"facebook: {e}; reconnect it on the Sources page")
                break
            except Exception as e:
                ctx.note(f"facebook: {g['handle']} failed: {e}")
                continue
            posts = extract_posts(blobs)
            if not posts:  # the page loaded but nothing in it looked like a post: Facebook changed, or a wall
                ctx.note(f"facebook: no posts read from {g['handle']} ({len(blobs)} JSON blocks, ended at "
                         f"{page.url[:80]})")
            title = g["title"] if g["title"] and not g["title"].startswith("http") else ""
            found = [l for p in posts if (p.get("created") or since) >= since
                     and (l := post_to_listing(g["handle"], title, p))]
            newest = max([p["created"] for p in posts if p.get("created")] + [since])
            ctx.db.update_channel("fb_group", g["handle"], cursor=str(newest), last_checked=int(time.time()),
                                  hits=g["hits"] + len(found), checks=g["checks"] + 1)
            out += found
            await _pause(4, 9)
        await page.close()
    return out


async def discover_groups(ctx: Context, terms: list[str]) -> int:
    """Find car groups with Facebook's own group search."""
    added = 0
    from .telegram import looks_relevant

    async with session():
        page = await (await _browser()).ctx.new_page()
        for term in terms:
            try:
                blobs = await _read(page, f"https://www.facebook.com/search/groups/?q={term}", scrolls=2)
            except LoggedOut:
                state_path().unlink(missing_ok=True)
                break
            except Exception as e:
                ctx.note(f"facebook: group search {term!r} failed: {e}")
                continue
            for url, name in find_groups(blobs):
                if looks_relevant(name, url):
                    added += ctx.db.add_channel("fb_group", url, name, "group")
            await _pause(3, 7)
        await page.close()
    return added


# --- login from the app ---------------------------------------------------------

_NEEDED = ("c_user", "xs")


def parse_cookies(text: str, site: str = "facebook") -> list[dict[str, Any]]:
    """Cookies copied from a browser where the spare account is logged in, in whatever form they came:
    a Cookie-Editor / EditThisCookie JSON export, a {"cookies": [...]} file, a cookies.txt, or "name=value; ..."."""
    text = (text or "").strip()
    pairs: dict[str, tuple[str, Optional[float]]] = {}
    try:
        data = json.loads(text)
        items: Any = data
        if isinstance(data, dict):
            lists = [v for v in data.values() if isinstance(v, list)]
            items = data["cookies"] if isinstance(data.get("cookies"), list) else lists[0] if lists else []
            if not items and "c_user" in data:  # {"c_user": "...", "xs": "..."}
                items = [{"name": k, "value": v} for k, v in data.items() if isinstance(v, str)]
        for c in items if isinstance(items, list) else []:
            if isinstance(c, dict) and c.get("name") and site in str(c.get("domain", site)):
                exp = c.get("expirationDate") or c.get("expires")
                pairs[str(c["name"])] = (str(c.get("value", "")), float(exp) if exp and float(exp) > 0 else None)
    except (ValueError, TypeError, AttributeError):
        for line in text.splitlines():
            cols = line.split("\t")
            if len(cols) >= 7 and site in cols[0]:  # cookies.txt
                pairs[cols[5]] = (cols[6].strip(), float(cols[4]) if cols[4].strip().isdigit() and int(cols[4]) else None)
        if not pairs:
            for part in re.split(r";\s*|\n", text.removeprefix("Cookie:").removeprefix("cookie:")):
                if "=" in part:
                    k, v = part.split("=", 1)
                    pairs[k.strip()] = (v.strip(), None)
    year = time.time() + 365 * 86400
    return [{"name": k, "value": v, "domain": f".{site}.com", "path": "/", "expires": exp or year,
             "httpOnly": k in ("xs", "fr", "datr", "sb", "sessionid"), "secure": True, "sameSite": "None"}
            for k, (v, exp) in pairs.items() if k and v]


def _describe(text: str) -> str:
    """What was pasted, without repeating any values (they're secret)."""
    try:
        data = json.loads(text)
    except ValueError:
        return f"got text with {len(re.findall(r'[^;=\\s]+=', text))} name=value pairs"
    if isinstance(data, dict):
        keys = ", ".join(list(data)[:6])
        enc = any(isinstance(v, str) and len(v) > 200 for v in data.values())
        return f"got a JSON object with {keys}" + (": it looks encrypted, so it's from a different extension" if enc else "")
    if isinstance(data, list):
        return f"got a list of {len(data)} cookies, none of them Facebook's login"
    return "got something that isn't cookies"


async def import_cookies(text: str) -> dict[str, str]:
    """Use a login made in your own browser (when Facebook shows the server a puzzle instead of logging in)."""
    cookies = parse_cookies(text)
    missing = [n for n in _NEEDED if n not in {c["name"] for c in cookies}]
    if missing:
        return {"state": "error", "message": f"Those cookies don't include {' and '.join(missing)} ({_describe(text)}). "
                                             "Easiest: fill in the c_user and xs boxes instead."}
    path = state_path()
    path.write_text(json.dumps({"cookies": cookies, "origins": []}))
    path.chmod(0o600)
    b = await _Browser(str(path)).__aenter__()
    try:
        page = await b.ctx.new_page()
        await page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
        await _pause(3, 5)
        if "/login" in page.url or "checkpoint" in page.url or not await b.has_session():
            path.unlink(missing_ok=True)
            return {"state": "error", "message": "Facebook didn't accept that login from the server "
                                                 f"({'security check' if 'checkpoint' in page.url else 'logged out'}). "
                                                 "Log in again in your browser and copy fresh cookies."}
        await b.save()
        return {"state": "ok", "message": "Connected with the login from your browser."}
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await b.browser.close()
        await b.pw.stop()


class Login:
    """One login attempt, driven step by step from the app (email+password, then maybe a code)."""

    def __init__(self):
        self.b: Optional[_Browser] = None
        self.page = None
        self.started = time.time()

    async def _state(self) -> dict[str, str]:
        await _pause(3, 5)
        if await self.b.has_session() and "checkpoint" not in self.page.url and "two_step" not in self.page.url:
            await self.b.save()
            await self.close()
            return {"state": "ok"}
        text = (await self.page.inner_text("body"))[:600]
        if re.search(r"arkose|captcha|matchkey|confirm (that )?you.re human|prove you.re not a robot", text, re.I):
            return {"state": "puzzle", "message": "Facebook wants the server to solve a puzzle, which it can't. "
                                                  "Use the login from your own browser instead (below)."}
        code_box = await self.page.query_selector(
            'input[name="approvals_code"], input[autocomplete="one-time-code"], input[name="email_code"], '
            'input[type="text"][inputmode="numeric"], input[type="number"]')
        if code_box:
            return {"state": "code", "message": text}
        if re.search(r"another device|approve|notification|check your", text, re.I):
            return {"state": "approve", "message": text}
        if await self.page.query_selector('input[name="pass"]'):
            return {"state": "error", "message": text or "Facebook didn't accept the login"}
        return {"state": "unknown", "message": text}

    async def start(self, email: str, password: str) -> dict[str, str]:
        self.b = await _Browser(None).__aenter__()
        self.page = await self.b.ctx.new_page()
        await self.page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
        await _pause(2, 4)
        for sel in ('button[data-cookiebanner="accept_button"]', 'button:has-text("Allow all cookies")',
                    'button:has-text("Accept all")'):
            btn = await self.page.query_selector(sel)
            if btn:
                await btn.click()
                await _pause(1, 2)
                break
        await self.page.fill('input[name="email"]', email)
        await _pause(0.5, 1.5)
        await self.page.fill('input[name="pass"]', password)
        await _pause(0.5, 1.5)
        await self.page.press('input[name="pass"]', "Enter")
        return await self._state()

    async def code(self, code: str) -> dict[str, str]:
        box = await self.page.query_selector(
            'input[name="approvals_code"], input[autocomplete="one-time-code"], input[name="email_code"], '
            'input[type="text"][inputmode="numeric"], input[type="number"], input[type="text"]')
        if not box:
            return await self._state()
        await box.fill(code.strip())
        await _pause(0.5, 1.5)
        await box.press("Enter")
        await _pause(3, 5)
        # "Save browser?" / "Remember this browser" style follow-ups: take the first button that continues.
        for _ in range(3):
            if await self.b.has_session() and "checkpoint" not in self.page.url:
                break
            btn = await self.page.query_selector('button[type="submit"], div[role="button"]:has-text("Continue")')
            if not btn:
                break
            await btn.click()
            await _pause(2, 4)
        return await self._state()

    async def check(self) -> dict[str, str]:
        return await self._state()

    async def close(self) -> None:
        if self.b:
            b, self.b = self.b, None
            await b.browser.close()
            await b.pw.stop()
