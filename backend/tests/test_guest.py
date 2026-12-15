import importlib
import logging


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCY_DATA", str(tmp_path))
    monkeypatch.setenv("AUTOCY_PASSWORD", "pw")
    from autocy import config as cfg
    importlib.reload(cfg)
    import autocy.api as api
    importlib.reload(api)
    from fastapi.testclient import TestClient
    return api, TestClient(api.app)


def test_guests_can_read_but_not_change(tmp_path, monkeypatch):
    api, c = _client(tmp_path, monkeypatch)
    assert c.get("/api/listings").status_code == 200
    assert c.get("/api/facets").status_code == 200
    assert c.get("/api/diag").status_code == 200
    for method, url, body in [("put", "/api/monid", {"key": "x"}), ("post", "/api/refresh", None),
                              ("post", "/api/update", None), ("delete", "/api/accounts/facebook", None),
                              ("post", "/api/accounts/telegram", {"step": "start"})]:
        assert getattr(c, method)(url, **({"json": body} if body else {})).status_code == 401, url


def test_diag_log_hides_personal_details(tmp_path, monkeypatch):
    api, c = _client(tmp_path, monkeypatch)
    logging.getLogger("autocy").warning("login failed for someone@example.com +35799123456 password=hunter2")
    text = "\n".join(c.get("/api/diag").json()["log"])
    assert "login failed" in text
    assert "example.com" not in text and "99123456" not in text and "hunter2" not in text


def test_update_log_never_shows_the_password(tmp_path, monkeypatch):
    api, c = _client(tmp_path, monkeypatch)
    (tmp_path / "update.log").write_text("==> HTTPS\nApp password:  secret123\nNext, in the app\n")
    assert "secret123" not in c.get("/api/status").json()["update_log"]
