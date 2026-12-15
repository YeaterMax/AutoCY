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
