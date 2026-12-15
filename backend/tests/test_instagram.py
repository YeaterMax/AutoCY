import asyncio
import time

import httpx

from autocy.sources import instagram


def _media(code, text, ts, user="cy_autos"):
    return {"code": code, "taken_at": ts, "caption": {"text": text}, "user": {"username": user},
            "image_versions2": {"candidates": [{"url": f"https://scontent.cdninstagram.com/{code}.jpg"}]}}


def test_posts_from_hashtag_and_profile_json():
    now = int(time.time())
    tag = {"data": {"recent": {"sections": [{"layout_content": {"medias": [
        {"media": _media("A1", "BMW 320d 2017, 95000 km, €14.500, Limassol", now)},
        {"media": _media("A2", "Sunset in Paphos", now)},
        {"media": _media("A3", "SOLD! Toyota Yaris 2015 €7.000", now)}]}}]}}}
    posts = {p["code"]: p for p in instagram.extract_posts(tag)}
    assert set(posts) == {"A1", "A2", "A3"} and posts["A1"]["user"] == "cy_autos"
    cars = {l.source_id: l for p in posts.values() if (l := instagram.post_to_listing(p, "#cypruscars"))}
    assert set(cars) == {"A1", "A3"} and cars["A1"].make == "BMW" and cars["A1"].price == 14500
    assert cars["A3"].status == "sold" and cars["A1"].url == "https://www.instagram.com/p/A1/"

    profile = {"data": {"user": {"edge_owner_to_timeline_media": {"edges": [{"node": {
        "shortcode": "B1", "taken_at_timestamp": now, "display_url": "https://scontent/x.jpg",
        "owner": {"username": "dealer"},
        "edge_media_to_caption": {"edges": [{"node": {"text": "Mercedes C200 2019 €23.000"}}]}}}]}}}}
    (p,) = instagram.extract_posts(profile)
    assert p["code"] == "B1" and p["text"].startswith("Mercedes") and p["images"] == ["https://scontent/x.jpg"]


def test_connect_needs_sessionid_and_a_working_login(tmp_path, monkeypatch):
    monkeypatch.setattr(instagram, "state_path", lambda: tmp_path / "instagram.json")
    r = asyncio.run(instagram.import_cookies("csrftoken=a; mid=b"))
    assert r["state"] == "error" and "sessionid" in r["message"]

    def fake_client(answer):
        def make(cookies):
            return httpx.AsyncClient(base_url=instagram.BASE, cookies=cookies,
                                     transport=httpx.MockTransport(lambda req: answer))
        return make

    monkeypatch.setattr(instagram, "_client", fake_client(httpx.Response(401, json={"message": "login_required"})))
    assert asyncio.run(instagram.import_cookies("sessionid=s; csrftoken=a"))["state"] == "error"
    assert not instagram.logged_in()
    monkeypatch.setattr(instagram, "_client", fake_client(httpx.Response(200, json={"data": {}})))
    assert asyncio.run(instagram.import_cookies("sessionid=s; csrftoken=a"))["state"] == "ok"
    assert instagram.logged_in() and instagram._cookies()["sessionid"] == "s"
