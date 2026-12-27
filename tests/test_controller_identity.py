import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt

import core.db as db
from core.api_routes import device_command_routes
from core.services import device_command_service


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "controller.db"))
    device_command_service.ensure_schema()
    app = FastAPI()
    app.include_router(device_command_routes.router)
    token = jwt.encode({"sub": "7"}, device_command_routes.SECRET_KEY, algorithm="HS256")
    return TestClient(app), {"Authorization": "Bearer " + token}


def test_controller_token_registration_queue_and_revoke(tmp_path, monkeypatch):
    client, auth = _setup(tmp_path, monkeypatch)
    registered = client.post("/devices/controllers", json={"name": "Test Browser"}, headers=auth)
    assert registered.status_code == 200
    data = registered.json()
    controller_id = data["controller_id"]
    raw_token = data["token"]
    assert controller_id.startswith("ctl_")
    assert raw_token

    with sqlite3.connect(str(tmp_path / "controller.db")) as conn:
        row = conn.execute(
            "SELECT token_hash,status FROM controller_devices WHERE controller_id=?", (controller_id,)
        ).fetchone()
    assert row[0] != raw_token
    assert len(row[0]) == 64
    assert row[1] == "active"

    listed = client.get("/devices/controllers", headers=auth)
    assert listed.status_code == 200
    assert controller_id in [c["controller_id"] for c in listed.json()["controllers"]]

    rejected = client.post(
        "/devices/commands",
        json={"target_device": "mobile-1", "content": '{"action":"mobile.state"}'},
        headers=auth,
    )
    assert rejected.status_code == 403

    queued = client.post(
        "/devices/commands",
        json={
            "target_device": "mobile-1",
            "content": '{"action":"mobile.state"}',
            "source_device": "spoofed-device",
        },
        headers={**auth, "X-SASES-Controller-Token": raw_token},
    )
    assert queued.status_code == 200
    command = queued.json()["command"]
    assert command["source_device"] == "controller:" + controller_id
    assert command["controller_id"] == controller_id

    revoked = client.post(f"/devices/controllers/{controller_id}/revoke", headers=auth)
    assert revoked.status_code == 200
    assert revoked.json()["ok"] is True
    after_revoke = client.post(
        "/devices/commands",
        json={"target_device": "mobile-1", "content": '{"action":"mobile.state"}'},
        headers={**auth, "X-SASES-Controller-Token": raw_token},
    )
    assert after_revoke.status_code == 403


def test_controller_token_is_user_scoped(tmp_path, monkeypatch):
    client, auth = _setup(tmp_path, monkeypatch)
    first = client.post("/devices/controllers", json={"name": "One"}, headers=auth).json()
    other_auth = {
        "Authorization": "Bearer "
        + jwt.encode({"sub": "8"}, device_command_routes.SECRET_KEY, algorithm="HS256")
    }
    rejected = client.post(
        "/devices/commands",
        json={"target_device": "mobile-1", "content": '{"action":"mobile.state"}'},
        headers={**other_auth, "X-SASES-Controller-Token": first["token"]},
    )
    assert rejected.status_code == 403
