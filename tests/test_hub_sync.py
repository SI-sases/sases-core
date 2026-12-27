from core.services import hub_sync_service


class _Response:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload
        self.text = ""

    def json(self):
        return self._payload


def test_base_sync_push_is_device_scoped_and_drops_private_fields(monkeypatch):
    local_data = {
        "/devices/identity": {"node_id": "node-test"},
        "/user/profile": {"username": "u", "credits": 99, "email": "x@example.com"},
        "/user/personality": {"mode": "default"},
        "/models/list": {"models": [{"id": "m1", "name": "Qwen", "api_key": "secret"}]},
        "/agents/list": {"agents": [{"agent_id": "a1", "name": "A"}]},
        "/agents/primary": {"primary_agent_id": "a1"},
        "/devices": {"devices": [{"device_id": "node-test", "name": "host", "type": "desktop",
                                   "online": True, "last_seen": "2026-12-24T01:00:00"}]},
    }
    monkeypatch.setattr(hub_sync_service, "_get", lambda base, token, path: local_data[path])
    calls = []

    def fake_post(url, headers=None, json=None, trust_env=None, timeout=None):
        calls.append((url, json))
        if url.endswith("/devices/register"):
            return _Response({"ok": True})
        if url.endswith("/devices/heartbeat"):
            return _Response({"ok": True})
        if url.endswith("/sync/push"):
            return _Response({"revision": 7, "applied": len(json["changes"])})
        raise AssertionError(url)

    monkeypatch.setattr(hub_sync_service.httpx, "post", fake_post)
    result = hub_sync_service.sync_local_base(1, "hub-token", "https://hz.example",
                                               local_base="http://local.example")
    assert result["device_id"] == "node-test"
    assert result["applied"] == 6
    register = [x for x in calls if x[0].endswith("/devices/register")]
    push = [x for x in calls if x[0].endswith("/sync/push")]
    assert len(register) == 1
    assert len(push) == 1
    changes = push[0][1]["changes"]
    assert all(c["entity_id"].startswith("node-test:") or c["collection"] in ("profile", "settings")
               for c in changes)
    serialized = str(changes)
    assert "secret" not in serialized
    assert "credits" not in serialized
    assert "email" not in serialized
    assert "last_seen" not in serialized
    assert "online" not in serialized
    assert any(c["collection"] == "models" for c in changes)
    assert any(c["collection"] == "agents" for c in changes)
    before_pushes = len([x for x in calls if x[0].endswith("/sync/push")])
    local_data["/devices"]["devices"][0]["last_seen"] = "2026-12-24T01:01:00"
    local_data["/devices"]["devices"][0]["online"] = False
    again = hub_sync_service.sync_local_base(
        1, "hub-token", "https://hz.example", local_base="http://local.example",
        previous_fingerprint=result["fingerprint"],
    )
    assert again["skipped"] is True
    assert again["applied"] == 0
    assert len([x for x in calls if x[0].endswith("/sync/push")]) == before_pushes
    assert len([x for x in calls if x[0].endswith("/devices/heartbeat")]) == 2
