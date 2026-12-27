import core.db as db
from core.services import sync_service


def test_push_snapshot_changes_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "sync.db"))
    result = sync_service.push(39, "remote-B", [
        {"collection": "models", "entity_id": "qwen", "op": "upsert",
         "payload": {"name": "Qwen", "model_type": "local"}},
        {"collection": "devices", "entity_id": "remote-B", "op": "upsert",
         "payload": {"name": "remote-B", "device_type": "desktop"}},
    ])
    assert result["applied"] == 2
    assert result["revision"] > 0
    boot = sync_service.bootstrap(39)
    assert len(boot["collections"]["models"]) == 1
    changes = sync_service.changes(39, 0)
    assert [c["entity_id"] for c in changes] == ["qwen", "remote-B"]
    sync_service.push(39, "remote-B", [{"collection": "models", "entity_id": "qwen", "op": "delete"}])
    boot2 = sync_service.bootstrap(39)
    assert boot2["collections"].get("models", []) == []


def test_secret_fields_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "sync2.db"))
    try:
        sync_service.push(39, "remote-B", [
            {"collection": "models", "entity_id": "x", "op": "upsert",
             "payload": {"api_key": "not-allowed"}},
        ])
    except ValueError as exc:
        assert "secret field" in str(exc)
    else:
        raise AssertionError("secret field was accepted")


def test_cursor_is_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "sync3.db"))
    sync_service.push(39, "remote-B", [{"collection": "profile", "entity_id": "u", "op": "upsert", "payload": {"name": "x"}}])
    cur = sync_service.set_cursor(39, "mobile", 999)
    assert cur["last_revision"] == 1
    assert sync_service.status(39, "mobile")["device_cursor"]["last_revision"] == 1


def test_new_accounts_are_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "sync4.db"))
    # A newly registered account starts empty and only sees its own changes.
    assert sync_service.bootstrap(1001)["revision"] == 0
    sync_service.push(1001, "pc-a", [
        {"collection": "profile", "entity_id": "me", "op": "upsert", "payload": {"name": "A"}},
    ])
    sync_service.push(1002, "pc-b", [
        {"collection": "profile", "entity_id": "me", "op": "upsert", "payload": {"name": "B"}},
    ])
    a = sync_service.bootstrap(1001)
    b = sync_service.bootstrap(1002)
    assert a["collections"]["profile"][0]["payload"]["name"] == "A"
    assert b["collections"]["profile"][0]["payload"]["name"] == "B"
    assert len(sync_service.changes(1001, 0)) == 1
    assert len(sync_service.changes(1002, 0)) == 1
    assert sync_service.changes(1001, 0)[0]["payload"]["name"] == "A"
    assert sync_service.changes(1002, 0)[0]["payload"]["name"] == "B"


def test_effective_collapses_per_device_duplicates(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "sync5.db"))
    sync_service.push(7, "legacy-device", [
        {"collection": "profile", "entity_id": "legacy:profile", "op": "upsert",
         "payload": {"username": "u", "display_name": "old"}},
        {"collection": "models", "entity_id": "legacy:model:m1", "op": "upsert",
         "payload": {"id": "m1", "name": "old"}},
        {"collection": "agents", "entity_id": "legacy:agent:a1", "op": "upsert",
         "payload": {"agent_id": "a1", "name": "old"}},
        {"collection": "devices", "entity_id": "legacy:device:d1", "op": "upsert",
         "payload": {"device_id": "d1", "name": "old"}},
    ])
    sync_service.push(7, "current-device", [
        {"collection": "profile", "entity_id": "profile", "op": "upsert",
         "payload": {"username": "u", "display_name": "current"}},
        {"collection": "models", "entity_id": "current:model:m1", "op": "upsert",
         "payload": {"id": "m1", "name": "current"}},
        {"collection": "agents", "entity_id": "current:agent:a1", "op": "upsert",
         "payload": {"agent_id": "a1", "name": "current"}},
        {"collection": "devices", "entity_id": "current:device:d1", "op": "upsert",
         "payload": {"device_id": "d1", "name": "current"}},
    ])
    result = sync_service.effective(7)
    by_key = {(x["collection"], x["key"]): x for x in result["items"]}
    assert by_key[("profile", "profile")]["payload"]["display_name"] == "current"
    assert by_key[("models", "m1")]["payload"]["name"] == "current"
    assert by_key[("agents", "a1")]["payload"]["name"] == "current"
    assert by_key[("devices", "d1")]["payload"]["name"] == "current"
    assert by_key[("profile", "profile")]["variants"] == 2
    assert by_key[("models", "m1")]["variants"] == 2


def test_push_is_idempotent_for_same_device_and_payload(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "sync6.db"))
    change = {"collection": "profile", "entity_id": "profile", "op": "upsert",
              "payload": {"username": "u", "display_name": "same"}}
    first = sync_service.push(8, "device-1", [change])
    second = sync_service.push(8, "device-1", [change])
    assert first["applied"] == 1
    assert second["applied"] == 0
    assert second["skipped"] == 1
    assert len(sync_service.changes(8, 0)) == 1
    other_device = sync_service.push(8, "device-2", [change])
    assert other_device["applied"] == 1
    assert other_device["skipped"] == 0
    assert sync_service.effective(8)["items"][0]["device_id"] == "device-2"
