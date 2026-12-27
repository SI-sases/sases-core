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
