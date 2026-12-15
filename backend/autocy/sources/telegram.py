"""Telegram channels and groups.

Public channels are read from their free web preview (t.me/s/<name>). With a logged-in
account (python -m autocy telegram-login) groups are read too, and Telegram's own search
is used to discover new car channels and groups.
"""

import asyncio
import json
import logging
import re
import time
from datetime import datetime
from typing import Optional

import httpx
from selectolax.parser import HTMLParser

from .. import parse
from ..config import config
from ..models import Listing
from .base import Context

log = logging.getLogger("autocy")

SOURCE = "telegram"
PREVIEW = "https://t.me/s/{handle}"
SEARCH_TERMS = [
    "cyprus cars", "cars cyprus", "cyprus car sale", "cyprus auto", "limassol cars", "larnaca cars",
    "paphos cars", "nicosia cars", "αυτοκίνητα κύπρος", "αυτοκινητα πωλησεις", "авто кипр", "машины кипр",
    "автомобили кипр", "авторынок кипр", "авто лимассол", "авто пафос", "авто ларнака",
]
_CAR_WORDS = re.compile(r"car|auto|авто|машин|αυτοκ|αμάξ|motor|drive|wheel", re.I)
_CY_WORDS = re.compile(r"cyp|кипр|κύπρ|κυπρ|limass|лимас|larn|ларн|paph|паф|nicos|никос|λεμεσ|λάρν|πάφ|λευκ|cy\b", re.I)
_ID_TAG = re.compile(r"#id([0-9a-f]{16,})", re.I)


def looks_relevant(title: str, handle: str) -> bool:
    text = f"{title} {handle}"
    north = parse.is_north(text) or re.search(r"north|север|kktc|trnc", text, re.I)
    return bool(_CAR_WORDS.search(text) and _CY_WORDS.search(text)) and not north


def message_to_listing(handle: str, msg_id: int, text: str, posted_at: Optional[int],
                       images: list[str]) -> Optional[Listing]:
    text = text.strip()
    if len(text) < 12 or not parse.is_car_for_sale(text) or parse.is_north(text):
        return None
    lines = [ln.strip(" 🔥🚗⛽⚙️🛣️📝💰🏠📲") for ln in text.splitlines()]
    title = next((ln for ln in lines if len(ln) > 3 and not ln.startswith("#")), text[:80])[:140]
    l = Listing(
        source=SOURCE,
        source_id=f"{handle}/{msg_id}",
        url=f"https://t.me/{handle}/{msg_id}",
        title=title,
        description=text[:4000],
        images=images,
        channel=handle,
        posted_at=posted_at,
        status="sold" if parse.is_sold(text) else "active",
    )
    l = parse.enrich(l)
    # A sale post needs at least a car and either a price or a year to be useful.
    return l if l.make and (l.price or l.year) else None


def _merge_albums(posts: list[dict]) -> list[dict]:
    """Some channels post the text and the photo album as two messages tagged with the same #id."""
    by_tag: dict[str, dict] = {}
    for p in posts:
        for tag in _ID_TAG.findall(p["text"]) + re.findall(r"ID объявления\s*#([0-9a-f]{16,})", p["text"]):
            by_tag.setdefault(tag.lower(), p)
    out = []
    for p in posts:
        tags = [t.lower() for t in _ID_TAG.findall(p["text"])]
        target = next((by_tag[t] for t in tags if by_tag.get(t) is not p and t in by_tag), None)
        if target is not None and len(p["text"]) < 200:
            target["images"] = target["images"] or p["images"]
            continue
        out.append(p)
    # Album posted right after a text post without photos.
    for a, b in zip(out, out[1:]):
        if not a["images"] and b["images"] and len(b["text"]) < 40 and b["id"] - a["id"] <= 12:
            a["images"] = b["images"]
    return out


def parse_preview(html: str, handle: str) -> list[dict]:
    tree = HTMLParser(html)
    posts = []
    for m in tree.css(".tgme_widget_message[data-post]"):
        post = m.attributes.get("data-post") or ""
        if "/" not in post:
            continue
        msg_id = int(post.rsplit("/", 1)[1])
        node = m.css_first(".tgme_widget_message_text")
        text = node.text(separator="\n") if node else ""
        t = m.css_first("time[datetime]")
        posted = int(datetime.fromisoformat(t.attributes["datetime"]).timestamp()) if t else None
        images = []
        for ph in m.css(".tgme_widget_message_photo_wrap"):
            style = ph.attributes.get("style") or ""
            mm = re.search(r"url\(['\"]?(?:&quot;)?([^'\")&]+)", style)
            if mm:
                images.append(mm.group(1))
        posts.append({"id": msg_id, "text": text, "posted": posted, "images": images})
    return _merge_albums(posts)


async def _preview_channel(http: httpx.AsyncClient, ctx: Context, ch: dict) -> list[Listing]:
    handle, cursor = ch["handle"], int(ch["cursor"] or 0)
    out, before, newest = [], None, cursor
    oldest_wanted = time.time() - config.backfill_days * 86400
    for _page in range(30 if cursor else 150):  # first visit: page back `backfill_days`
        url = PREVIEW.format(handle=handle) + (f"?before={before}" if before else "")
        r = await http.get(url)
        if r.status_code != 200:
            ctx.note(f"telegram: @{handle} preview HTTP {r.status_code}")
            break
        if "tgme_widget_message" not in r.text:
            if not out and _page == 0:
                ctx.note(f"telegram: @{handle} has no public preview (group or private)")
                ctx.db.update_channel("telegram", handle, kind="group", last_checked=int(time.time()))
                return out
            break
        posts = parse_preview(r.text, handle)
        if not posts:
            break
        newest = max(newest, max(p["id"] for p in posts))
        for p in posts:
            if p["id"] > cursor:
                l = message_to_listing(handle, p["id"], p["text"], p["posted"], p["images"])
                if l:
                    out.append(l)
        oldest = min(p["id"] for p in posts)
        if oldest <= cursor or min((p["posted"] or 0) for p in posts) < oldest_wanted:
            break
        before = oldest
    ctx.db.update_channel("telegram", handle, cursor=str(newest), last_checked=int(time.time()),
                          hits=ch["hits"] + len(out), checks=ch["checks"] + 1)
    return out


# --- account (Telethon) ------------------------------------------------------

def _keys_path():
    return config.data_dir / "telegram_app.json"


def app_keys() -> tuple[int, str]:
    """The Telegram app's api_id/api_hash: from the env file, or as entered in the app."""
    if config.telegram_api_id and config.telegram_api_hash:
        return config.telegram_api_id, config.telegram_api_hash
    try:
        d = json.loads(_keys_path().read_text())
        return int(d["api_id"]), str(d["api_hash"])
    except (OSError, ValueError, KeyError):
        return 0, ""


def _client():
    from telethon import TelegramClient

    api_id, api_hash = app_keys()
    return TelegramClient(str(config.telegram_session), api_id, api_hash)


_shared = None
_shared_lock = asyncio.Lock()


async def shared_client():
    """One connected client for scheduled runs and live searches (the session file allows one user)."""
    global _shared
    async with _shared_lock:
        if _shared is None:
            c = _client()
            await c.connect()
            if not await c.is_user_authorized():
                await c.disconnect()
                raise RuntimeError("Telegram account is not logged in (run: autocy telegram-login)")
            _shared = c
        elif not _shared.is_connected():
            await _shared.connect()
    return _shared


async def disconnect() -> None:
    global _shared
    async with _shared_lock:
        if _shared is not None:
            await _shared.disconnect()
            _shared = None


def account_ready() -> bool:
    return bool(all(app_keys()) and config.telegram_session.exists())


class Login:
    """Logging the account in from the app: phone number, then the code Telegram sends, then the 2FA password."""

    def __init__(self):
        self.client = None
        self.phone = ""
        self.started = time.time()

    async def start(self, phone: str, api_id: str = "", api_hash: str = "") -> dict[str, str]:
        if str(api_id).strip() and api_hash.strip():
            path = _keys_path()
            path.write_text(json.dumps({"api_id": int(str(api_id).strip()), "api_hash": api_hash.strip()}))
            path.chmod(0o600)
        if not all(app_keys()):
            return {"state": "keys", "message": "Enter the api_id and api_hash from my.telegram.org first."}
        await disconnect()  # the new account replaces the old session
        config.telegram_session.unlink(missing_ok=True)
        self.client = _client()
        await self.client.connect()
        self.phone = phone.strip()
        await self.client.send_code_request(self.phone)
        return {"state": "code", "message": "Telegram sent a login code to the Telegram app on that phone."}

    async def code(self, code: str) -> dict[str, str]:
        from telethon import errors

        try:
            await self.client.sign_in(self.phone, code.strip())
        except errors.SessionPasswordNeededError:
            return {"state": "password", "message": "This account has a two-step verification password."}
        except (errors.PhoneCodeInvalidError, errors.PhoneCodeExpiredError) as e:
            return {"state": "code", "message": f"That code didn't work ({type(e).__name__}). Try again."}
        return await self._done()

    async def password(self, password: str) -> dict[str, str]:
        from telethon import errors

        try:
            await self.client.sign_in(password=password)
        except errors.PasswordHashInvalidError:
            return {"state": "password", "message": "Wrong password. Try again."}
        return await self._done()

    async def _done(self) -> dict[str, str]:
        me = await self.client.get_me()
        await self.close()
        return {"state": "ok", "message": f"Connected as {me.first_name or ''} (@{me.username or me.id})."}

    async def close(self) -> None:
        if self.client is not None:
            await self.client.disconnect()
            self.client = None


async def _photo(client, handle: str, msg) -> list[str]:
    """Download a message's photo once and return its local URL."""
    if msg is None:
        return []
    media_dir = config.data_dir / "media" / "telegram" / handle
    media_dir.mkdir(parents=True, exist_ok=True)
    path = media_dir / f"{msg.id}.jpg"
    if not path.exists():
        try:
            await client.download_media(msg, file=str(path), thumb=-1)
        except Exception as e:
            log.info("telegram: photo %s/%s failed: %s", handle, msg.id, e)
    return [f"/media/telegram/{handle}/{msg.id}.jpg"] if path.exists() else []


def _sender(msg) -> Optional[str]:
    return "@" + msg.sender.username if msg.sender and getattr(msg.sender, "username", None) else None


async def _account_channel(client, ctx: Context, ch: dict) -> list[Listing]:
    handle, cursor = ch["handle"], int(ch["cursor"] or 0)
    out, newest = [], cursor
    albums: dict[int, list] = {}
    msgs = []
    oldest_wanted = time.time() - config.backfill_days * 86400
    async for msg in client.iter_messages(handle, limit=1000 if cursor else 3000, min_id=cursor):
        if msg.date.timestamp() < oldest_wanted:
            break
        newest = max(newest, msg.id)
        msgs.append(msg)
        if msg.grouped_id:
            albums.setdefault(msg.grouped_id, []).append(msg)
    for msg in msgs:
        text = msg.message or ""
        if not text:
            continue
        photo_msg = msg if msg.photo else next((m for m in albums.get(msg.grouped_id or -1, []) if m.photo), None)
        l = message_to_listing(handle, msg.id, text, int(msg.date.timestamp()), await _photo(client, handle, photo_msg))
        if l:
            l.seller = _sender(msg)
            out.append(l)
    ctx.db.update_channel("telegram", handle, cursor=str(newest), last_checked=int(time.time()),
                          hits=ch["hits"] + len(out), checks=ch["checks"] + 1)
    return out


async def discover_with_account(ctx: Context) -> int:
    from telethon import functions
    from telethon.tl.types import Channel

    added = 0
    client = await shared_client()
    for term in SEARCH_TERMS:
        try:
            res = await client(functions.contacts.SearchRequest(q=term, limit=50))
        except Exception as e:
            ctx.note(f"telegram search {term!r} failed: {e}")
            continue
        for chat in res.chats:
            if isinstance(chat, Channel) and chat.username and looks_relevant(chat.title, chat.username):
                kind = "group" if chat.megagroup else "channel"
                added += ctx.db.add_channel("telegram", chat.username, chat.title, kind)
    return added


# --- entry point -------------------------------------------------------------

async def scrape(ctx: Context) -> list[Listing]:
    channels = ctx.db.channels("telegram")
    if not channels:
        ctx.note("telegram: no channels yet (discovery adds them)")
        return []
    out: list[Listing] = []
    if account_ready():
        client = await shared_client()
        for ch in channels:
            try:
                out += await _account_channel(client, ctx, ch)
            except Exception as e:
                ctx.note(f"telegram: @{ch['handle']} failed: {e}")
                ctx.db.update_channel("telegram", ch["handle"], last_checked=int(time.time()))
        return out
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, verify=config.ca_bundle or True,
                                 headers={"User-Agent": "Mozilla/5.0"}) as http:
        for ch in channels:
            if ch["kind"] == "group":
                continue  # groups need the account
            try:
                out += await _preview_channel(http, ctx, ch)
            except httpx.HTTPError as e:
                ctx.note(f"telegram: @{ch['handle']} failed: {e}")
    return out


# --- live search -------------------------------------------------------------

def search_terms(make: list[str], q: str = "") -> list[str]:
    """Words to search Telegram for: each chosen make plus its Cyrillic/Greek spelling, or the free text."""
    from .. import vocab

    terms = []
    for m in make[:2]:
        terms.append(vocab.search_name(m))
        terms += [a for a in vocab.MAKES.get(m, []) if not a.isascii()][:1]
    if not terms and q.strip():
        terms.append(q.strip())
    return terms


async def _search_account(client, handle: str, term: str, limit: int, photos: list[int]) -> list[Listing]:
    out = []
    async for msg in client.iter_messages(handle, search=term, limit=limit):
        text = msg.message or ""
        l = message_to_listing(handle, msg.id, text, int(msg.date.timestamp()), []) if text else None
        if l:
            if msg.photo and photos[0] > 0:  # a few photos per search; the rest show without one
                photos[0] -= 1
                l.images = await _photo(client, handle, msg)
            l.seller = _sender(msg)
            out.append(l)
    return out


async def _search_preview(http: httpx.AsyncClient, handle: str, term: str) -> list[Listing]:
    r = await http.get(PREVIEW.format(handle=handle), params={"q": term})
    if r.status_code != 200:
        return []
    return [l for p in parse_preview(r.text, handle)
            if (l := message_to_listing(handle, p["id"], p["text"], p["posted"], p["images"]))]


COOLDOWN_KEY = "telegram_cooldown_until"


async def search(ctx: Context, terms: list[str], limit: int = 30, concurrency: int = 3, timeout: float = 60,
                 max_channels: int = 25, max_photos: int = 12) -> list[Listing]:
    """Search the busiest channels/groups for `terms` right now (free) and return what was found in time.

    Uses the account's search when it is logged in (groups included); otherwise the web preview's search, which
    misses many posts. A FloodWait from Telegram pauses live searches until it has passed.
    """
    if not terms or time.time() < (ctx.db.get(COOLDOWN_KEY) or 0):
        return []
    use_account = account_ready()
    channels = [c for c in ctx.db.channels("telegram") if use_account or c["kind"] != "group"]
    channels = sorted(channels, key=lambda c: -c["hits"])[:max_channels]
    sem = asyncio.Semaphore(concurrency)
    out: list[Listing] = []
    stop = asyncio.Event()

    async def one(do, handle: str, term: str) -> None:
        async with sem:
            if stop.is_set():
                return
            try:
                out.extend(await do(handle, term))
            except Exception as e:  # FloodWait, private chat, renamed channel...
                seconds = getattr(e, "seconds", None)
                if seconds and type(e).__name__.startswith("FloodWait"):
                    ctx.db.set(COOLDOWN_KEY, int(time.time()) + int(seconds))
                    ctx.note(f"telegram: asked to slow down for {seconds}s; live Telegram search paused")
                    stop.set()
                else:
                    log.info("telegram search @%s %r: %s", handle, term, e)

    async def run_all(do) -> None:
        tasks = [asyncio.ensure_future(one(do, ch["handle"], term)) for ch in channels for term in terms]
        if not tasks:
            return
        _, pending = await asyncio.wait(tasks, timeout=timeout)
        for t in pending:
            t.cancel()
        if pending:
            ctx.note(f"telegram: {len(pending)} of {len(tasks)} channel searches didn't finish in time")

    if use_account:
        client = await shared_client()
        photos = [max_photos]
        await run_all(lambda h, t: _search_account(client, h, t, limit, photos))
    else:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True, verify=config.ca_bundle or True,
                                     headers={"User-Agent": "Mozilla/5.0"}) as http:
            await run_all(lambda h, t: _search_preview(http, h, t))
    return out
