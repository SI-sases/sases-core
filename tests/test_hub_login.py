import sqlite3

import core.db as db
from core.services import hub_auth_service


def _users_db(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, "
                "password_hash TEXT, sases_id TEXT)")
    con.commit()
    con.close()


def test_any_new_hub_account_creates_local_mapping(tmp_path, monkeypatch):
    path = str(tmp_path / "hub_login.db")
    _users_db(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("SASES_HUB_AUTO_BASE_SYNC", "0")
    identity = {"user_id": 501, "username": "new_hub_user", "sases_id": "sases_newhub01", "token": "hub"}
    monkeypatch.setattr(hub_auth_service, "_hub_identity", lambda u, p: identity)

    first = hub_auth_service.login_with_hub("new_hub_user", "secret123")
    second = hub_auth_service.login_with_hub("new_hub_user", "secret123")
    assert first["created"] is True
    assert second["created"] is False
    assert first["user_id"] == second["user_id"]
    assert first["sases_id"] == "sases_newhub01"

    con = sqlite3.connect(path)
    rows = con.execute("SELECT username,sases_id FROM users").fetchall()
    con.close()
    assert rows == [("new_hub_user", "sases_newhub01")]


def test_on_identity_receives_hub_token_without_leaking(tmp_path, monkeypatch):
    path = str(tmp_path / "hub_login_bind.db")
    _users_db(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("SASES_HUB_AUTO_BASE_SYNC", "0")
    identity = {"user_id": 503, "username": "bind_hub_user", "sases_id": "sases_newhub03",
                "token": "secret-hub-token-xyz"}
    monkeypatch.setattr(hub_auth_service, "_hub_identity", lambda u, p: identity)
    monkeypatch.setattr(hub_auth_service, "hub_url", lambda: "https://hub.example")
    seen = []

    result = hub_auth_service.login_with_hub(
        "bind_hub_user", "secret123", on_identity=lambda base, token: seen.append((base, token)))

    assert seen == [("https://hub.example", "secret-hub-token-xyz")]
    assert "secret-hub-token-xyz" not in str(result)


class _Response:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


def test_register_with_hub_creates_local_mapping(tmp_path, monkeypatch):
    path = str(tmp_path / "hub_register.db")
    _users_db(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("SASES_HUB_AUTO_BASE_SYNC", "0")
    monkeypatch.setattr(hub_auth_service, "hub_url", lambda: "https://hub.example")
    monkeypatch.setattr(hub_auth_service.httpx, "post",
                        lambda *args, **kwargs: _Response(200, {"access_token": "hub"}))
    identity = {"user_id": 601, "username": "reg_user", "sases_id": "sases_reg01",
                "token": "secret-token"}
    monkeypatch.setattr(hub_auth_service, "_hub_identity", lambda u, p: identity)
    result = hub_auth_service.register_with_hub("reg_user", "secret123", "reg@example.com")
    assert result["username"] == "reg_user"
    assert result["sases_id"] == "sases_reg01"
    assert "secret-token" not in str(result)


def test_register_with_hub_rejects_and_creates_no_local_user(tmp_path, monkeypatch):
    path = str(tmp_path / "hub_register_reject.db")
    _users_db(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("SASES_HUB_AUTO_BASE_SYNC", "0")
    monkeypatch.setattr(hub_auth_service, "hub_url", lambda: "https://hub.example")
    monkeypatch.setattr(hub_auth_service.httpx, "post",
                        lambda *args, **kwargs: _Response(409, {"detail": "username exists"}))
    try:
        hub_auth_service.register_with_hub("taken", "secret123")
    except hub_auth_service.HubLoginError as exc:
        assert exc.status_code == 409
        assert "username exists" in exc.detail
    else:
        raise AssertionError("registration rejection was not propagated")
    con = sqlite3.connect(path)
    assert con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    con.close()


def test_local_username_collision_is_rejected(tmp_path, monkeypatch):
    path = str(tmp_path / "hub_login_collision.db")
    _users_db(path)
    con = sqlite3.connect(path)
    con.execute("INSERT INTO users(username,password_hash,sases_id) VALUES(?,?,?)",
                ("taken_name", "hash", "sases_other"))
    con.commit()
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("SASES_HUB_AUTO_BASE_SYNC", "0")
    monkeypatch.setattr(hub_auth_service, "_hub_identity", lambda u, p: {
        "user_id": 502, "username": "taken_name", "sases_id": "sases_newhub02", "token": "hub"})
    try:
        hub_auth_service.login_with_hub("taken_name", "secret123")
    except hub_auth_service.HubLoginError as exc:
        assert exc.status_code == 409
    else:
        raise AssertionError("username collision was not rejected")
