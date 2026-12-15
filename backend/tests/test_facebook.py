import json

from autocy.sources import facebook


def _story(post_id, text, created, photo=None):
    story = {
        "__typename": "Story", "post_id": post_id, "id": "UzpfS" + post_id,
        "url": f"https://www.facebook.com/groups/648555058612173/posts/{post_id}/",
        "actors": [{"__typename": "User", "name": "Andreas P."}],
        "comet_sections": {
            "content": {"story": {"message": {"text": text},
                                  "attachments": [{"styles": {"attachment": {"media": {
                                      "photo_image": {"uri": photo}} if photo else {}}}}]}},
            "context_layout": {"story": {"comet_sections": {"metadata": [{"story": {"creation_time": created}}]}}},
        },
    }
    return {"data": {"node": {"group_feed": {"edges": [{"node": story}]}}}}


def test_posts_are_found_in_page_json_and_graphql_responses():
    page = ('<html><script type="application/json" data-sjs>' + json.dumps({"require": [[
        "x", [_story("111", "Toyota Yaris 2015 hybrid, 85000 km, €8,500, Limassol", 1765000000,
                     "https://scontent.xx.fbcdn.net/v/a.jpg")]]]}) + "</script></html>")
    graphql = "for (;;);" + json.dumps(_story("222", "Продаю Mazda 3 2014 год, 7900€", 1764900000)) + "\n" + \
        json.dumps({"label": "x", "data": {}})
    blobs = list(facebook.json_blobs(page)) + list(facebook.json_blobs(graphql))
    posts = {p["id"]: p for p in facebook.extract_posts(blobs)}
    assert set(posts) == {"111", "222"}
    assert posts["111"]["created"] == 1765000000 and posts["111"]["images"] == ["https://scontent.xx.fbcdn.net/v/a.jpg"]
    assert posts["111"]["author"] == "Andreas P." and posts["111"]["url"].endswith("/posts/111/")
    l = facebook.post_to_listing("https://www.facebook.com/groups/648555058612173/", "Cyprus cars", posts["111"])
    assert l.make == "Toyota" and l.year == 2015 and l.price == 8500 and l.channel == "Cyprus cars"
    assert l.source == "fb_groups" and l.status == "active"
    sold = facebook.post_to_listing("g", "", {**posts["222"], "text": "SOLD " + posts["222"]["text"]})
    assert sold.make == "Mazda" and sold.status == "sold"


def test_non_car_posts_are_skipped():
    posts = facebook.extract_posts([_story("333", "Looking for a cheap car up to 3000", 1765000000)])
    assert facebook.post_to_listing("g", "", posts[0]) is None


def test_group_search_results():
    blob = {"data": {"results": [
        {"__typename": "Group", "id": "648555058612173", "name": "Cars for sale Cyprus",
         "url": "https://www.facebook.com/groups/648555058612173/"},
        {"__typename": "Group", "id": "99", "name": "Авто Кипр продажа"},
        {"__typename": "User", "id": "5", "name": "Someone"},
    ]}}
    assert sorted(facebook.find_groups([blob])) == [
        ("https://www.facebook.com/groups/648555058612173/", "Cars for sale Cyprus"),
        ("https://www.facebook.com/groups/99/", "Авто Кипр продажа")]


def test_facebook_groups_turn_on_by_default_once_logged_in(tmp_path, monkeypatch):
    from autocy import scrape
    from autocy.db import DB

    monkeypatch.setattr(scrape.config, "data_dir", tmp_path)
    db = DB(tmp_path / "t.db")
    assert "fb_groups" in scrape.settings(db)["sources_off"]
    facebook.state_path().write_text("{}")
    assert scrape.settings(db)["sources_off"] == ["instagram"]


def test_telegram_app_keys_from_the_app(tmp_path, monkeypatch):
    from autocy.sources import telegram

    monkeypatch.setattr(telegram.config, "data_dir", tmp_path)
    monkeypatch.setattr(telegram.config, "telegram_api_id", 0)
    monkeypatch.setattr(telegram.config, "telegram_api_hash", "")
    assert telegram.app_keys() == (0, "")
    (tmp_path / "telegram_app.json").write_text('{"api_id": 123, "api_hash": "abc"}')
    assert telegram.app_keys() == (123, "abc")


async def test_marketplace_uses_the_facebook_account_when_connected(tmp_path, monkeypatch):
    import gzip
    from pathlib import Path

    from autocy.db import DB
    from autocy.sources import browser, fb_marketplace
    from autocy.sources.base import Context

    html = gzip.decompress((Path(__file__).parent / "fixtures" / "fb_marketplace_island.html.gz").read_bytes()).decode()
    via_account, via_anon = [], []

    async def account_page(url, ready, timeout_s=30):
        via_account.append(url)
        return html if ready(html) else None

    async def anon(url, ready, timeout_s=45, give_up=None):
        via_anon.append(url)
        return None

    async def no_sleep(*a):
        return None

    class NoMonid:
        async def fetch_html(self, url, wait_ms=0):
            raise AssertionError("should not pay")

    monkeypatch.setattr(facebook, "logged_in", lambda: True)
    monkeypatch.setattr(facebook, "fetch_page", account_page)
    monkeypatch.setattr(browser, "fetch", anon)
    monkeypatch.setattr(fb_marketplace.asyncio, "sleep", no_sleep)
    ctx = Context(db=DB(tmp_path / "t.db"), monid=NoMonid())
    listings, _ = await fb_marketplace.scrape(ctx, "limassol", 200, 3, sweep=True, use_browser=True)
    assert len(via_account) == 3 and not via_anon and listings


def test_account_never_sweeps_marketplace_and_reads_few_pages(tmp_path, monkeypatch):
    from autocy import live, scrape
    from autocy.db import DB

    db = DB(tmp_path / "t.db")
    assert scrape.sweep_due(db, "fb_marketplace")
    monkeypatch.setattr(facebook, "logged_in", lambda: True)
    assert not scrape.sweep_due(db, "fb_marketplace") and scrape.sweep_due(db, "bazaraki")
    p = live.plan({"make": ["BMW", "Audi", "Kia"]}, [])
    assert p["fb_marketplace"]["pages"] == 1 and len(p["fb_marketplace"]["queries"]) == 2


def test_cookies_from_a_browser_in_any_form():
    from autocy.sources.facebook import parse_cookies

    editor = '[{"domain":".facebook.com","name":"c_user","value":"100","expirationDate":1999999999},' \
             '{"domain":".facebook.com","name":"xs","value":"a%3Ab"},{"domain":".google.com","name":"x","value":"y"}]'
    for text in (editor, "c_user=100; xs=a%3Ab; datr=zz", "Cookie: c_user=100; xs=a%3Ab",
                 ".facebook.com\tTRUE\t/\tTRUE\t1999999999\tc_user\t100\n.facebook.com\tTRUE\t/\tTRUE\t0\txs\ta%3Ab"):
        got = {c["name"]: c for c in parse_cookies(text)}
        assert got["c_user"]["value"] == "100" and got["xs"]["value"] == "a%3Ab", text
        assert "x" not in got and got["xs"]["httpOnly"] and got["xs"]["domain"] == ".facebook.com"


def test_cookie_import_needs_the_login_cookies(tmp_path, monkeypatch):
    import asyncio
    from autocy.sources import facebook

    monkeypatch.setattr(facebook, "state_path", lambda: tmp_path / "facebook.json")
    r = asyncio.run(facebook.import_cookies("datr=1; sb=2"))
    assert r["state"] == "error" and "c_user" in r["message"]
    assert not (tmp_path / "facebook.json").exists()
