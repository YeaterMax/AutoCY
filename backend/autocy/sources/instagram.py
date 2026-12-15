"""Instagram through a logged-in spare account: hashtag and profile posts for free.

Connected from the app (Sources → Accounts → Instagram) by pasting the cookie header of a browser where the spare
account is logged in; Instagram blocks password logins from servers. The session is kept in data/instagram.json.
Posts are read from the same JSON endpoints instagram.com itself uses, a few channels per run with pauses.
"""

import asyncio
import json
import logging
import random
import time
from typing import Any, Iterator, Optional

import httpx

from .. import parse
from ..config import config
from ..models import Listing
from .base import Context
from .facebook import parse_cookies
from .social import _sale_listing

log = logging.getLogger("autocy")

SOURCE = "instagram"
BASE = "https://www.instagram.com"
APP_ID = "936619743392459"  # instagram.com's own web app id, sent by every page of the site
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/136.0.0.0 Safari/537.36")
MAX_CHANNELS = 30


class LoggedOut(RuntimeError):
    pass


def state_path():
    return config.data_dir / "instagram.json"


def logged_in() -> bool:
    return state_path().exists()


def _cookies() -> dict[str, str]:
    try:
        return json.loads(state_path().read_text())["cookies"]
    except (OSError, ValueError, KeyError):
        return {}


def _save(cookies: dict[str, str]) -> None:
    path = state_path()
    path.write_text(json.dumps({"cookies": cookies}))
    path.chmod(0o600)


def _client(cookies: dict[str, str]) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=BASE, cookies=cookies, timeout=30, follow_redirects=False, verify=config.ca_bundle or True,
        headers={"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9", "X-IG-App-ID": APP_ID,
                 "X-CSRFToken": cookies.get("csrftoken", ""), "X-Requested-With": "XMLHttpRequest",
                 "Referer": BASE + "/"})


async def _get(client: httpx.AsyncClient, path: str, params: dict[str, str]) -> dict:
    r = await client.get(path, params=params)
    if r.status_code in (401, 403) or (r.is_redirect and "login" in r.headers.get("location", "")):
        raise LoggedOut(f"HTTP {r.status_code}")
    if r.status_code == 429:
        raise RuntimeError("Instagram asked to slow down")
    try:
        data = r.json()
    except ValueError:
        if "login" in r.text[:3000].lower():
            raise LoggedOut("login page")
        raise RuntimeError(f"HTTP {r.status_code}, not JSON")
    if data.get("require_login") or data.get("message") in ("login_required", "checkpoint_required",
                                                            "challenge_required"):
        raise LoggedOut(str(data.get("message") or "login required"))
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {str(data.get('message', ''))[:100]}")
    return data


# --- reading posts out of Instagram's JSON -----------------------------------

def _walk(obj: Any) -> Iterator[dict]:
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)


def _caption(d: dict) -> str:
    cap = d.get("caption")
    if isinstance(cap, dict):
        return cap.get("text") or ""
    if isinstance(cap, str):
        return cap
    edges = ((d.get("edge_media_to_caption") or {}).get("edges") or [])
    return ((edges[0].get("node") or {}).get("text") or "") if edges else ""


def _image(d: dict) -> Optional[str]:
    cands = (d.get("image_versions2") or {}).get("candidates") or []
    return (cands[0].get("url") if cands else None) or d.get("display_url") or d.get("thumbnail_src")


def extract_posts(data: Any) -> list[dict]:
    """Every post in a hashtag or profile response, whatever the layout: {code, text, created, images, user}."""
    posts: dict[str, dict] = {}
    for d in _walk(data):
        code = d.get("code") or d.get("shortcode")
        created = d.get("taken_at") or d.get("taken_at_timestamp")
        if not isinstance(code, str) or not isinstance(created, (int, float)):
            continue
        images = [u for u in [_image(d), *[_image(c) for c in d.get("carousel_media") or [] if isinstance(c, dict)]]
                  if u]
        user = (d.get("user") or d.get("owner") or {}).get("username")
        post = {"code": code, "text": _caption(d), "created": int(created), "images": list(dict.fromkeys(images))[:12],
                "user": user, "location": (d.get("location") or {}).get("name")}
        if len(post["text"]) >= len(posts.get(code, {}).get("text", "")):
            posts[code] = post
    return list(posts.values())


def post_to_listing(p: dict, channel: str) -> Optional[Listing]:
    l = _sale_listing(SOURCE, p["code"], f"{BASE}/p/{p['code']}/", "", p["text"], images=p["images"],
                      seller="@" + p["user"] if p.get("user") else None, channel=p.get("user") or channel,
                      posted_at=p["created"], location=p.get("location"))
    if l:
        l.status = "sold" if parse.is_sold(p["text"]) else "active"
    return l


# --- runs and connecting -----------------------------------------------------

async def _fetch(client: httpx.AsyncClient, ch: dict) -> dict:
    handle = ch["handle"].lstrip("#@")
    if ch.get("kind") == "hashtag":
        return await _get(client, "/api/v1/tags/web_info/", {"tag_name": handle})
    return await _get(client, "/api/v1/users/web_profile_info/", {"username": handle})


async def scrape(ctx: Context, max_channels: int = MAX_CHANNELS) -> list[Listing]:
    cookies = _cookies()
    if not cookies:
        return []
    out: list[Listing] = []
    chans = sorted(ctx.db.channels(SOURCE), key=lambda c: (c.get("kind") != "hashtag", -(c.get("hits") or 0)))
    async with _client(cookies) as client:
        for i, ch in enumerate(chans[:max_channels]):
            if i:
                await asyncio.sleep(random.uniform(4, 9))  # a person scrolling, not a crawler
            try:
                data = await _fetch(client, ch)
            except LoggedOut as e:
                log.info("instagram: logged out (%s)", e)
                state_path().unlink(missing_ok=True)
                ctx.note("instagram: the account was logged out: connect it again on the Sources page")
                break
            except Exception as e:
                ctx.note(f"instagram: {ch['handle']}: {e}")
                if "slow down" in str(e):
                    break
                continue
            last = ch.get("last_checked") or 0
            since = last - 2 * 86400 if last else time.time() - config.backfill_days * 86400
            posts = [p for p in extract_posts(data) if p["created"] >= since]
            found = [l for p in posts if (l := post_to_listing(p, ch["handle"]))]
            ctx.db.update_channel(SOURCE, ch["handle"], last_checked=int(time.time()),
                                  hits=(ch.get("hits") or 0) + len(found), checks=(ch.get("checks") or 0) + 1)
            if ch.get("kind") == "hashtag":  # accounts that keep posting cars are worth following directly
                for l in found:
                    if l.channel:
                        ctx.db.add_channel(SOURCE, l.channel, l.channel, "profile")
            out += found
        if logged_in():
            _save({**cookies, **{k: v for k, v in client.cookies.items() if v}})
    ctx.note(f"instagram: {len(out)} cars from {min(len(chans), max_channels)} hashtags/accounts")
    return out


async def import_cookies(text: str) -> dict[str, str]:
    cookies = {c["name"]: c["value"] for c in parse_cookies(text, site="instagram")}
    if "sessionid" not in cookies:
        return {"state": "error", "message": "That doesn't include Instagram's login (sessionid): copy the cookie "
                                             "value again from instagram.com while logged in with the spare account."}
    try:
        async with _client(cookies) as client:
            await _get(client, "/api/v1/tags/web_info/", {"tag_name": "cypruscars"})
    except LoggedOut:
        return {"state": "error", "message": "Instagram didn't accept that login from the server. Log in again in "
                                             "your browser and copy a fresh cookie value."}
    _save(cookies)
    return {"state": "ok", "message": "Connected with the login from your browser."}
