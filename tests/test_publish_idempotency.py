import core.db as db
from core.services import node_workspace_service


def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "publish.db"))
    monkeypatch.setattr(db, "_INIT_DONE", False)
    db.init_db()


def test_completed_publish_key_replays_without_second_call(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    calls = []

    def fake(*args, **kwargs):
        calls.append(args)
        return {"manifest": {"node_uid": "u.test.g1"}}

    monkeypatch.setattr(node_workspace_service, "_publish_graph_impl", fake)
    first = node_workspace_service.publish_graph(
        "owner", "g1", {"nodes": []}, idempotency_key="key-1")
    second = node_workspace_service.publish_graph(
        "owner", "g1", {"nodes": []}, idempotency_key="key-1")
    assert len(calls) == 1
    assert second["manifest"] == first["manifest"]
    assert second["idempotent_replay"] is True


def test_failed_publish_key_is_not_retried_silently(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    calls = []

    def boom(*args, **kwargs):
        calls.append(args)
        raise ValueError("boom")

    monkeypatch.setattr(node_workspace_service, "_publish_graph_impl", boom)
    try:
        node_workspace_service.publish_graph("owner", "g1", {}, idempotency_key="key-2")
        raise AssertionError("expected failure")
    except ValueError as exc:
        assert "boom" in str(exc)
    try:
        node_workspace_service.publish_graph("owner", "g1", {}, idempotency_key="key-2")
        raise AssertionError("expected replay refusal")
    except ValueError as exc:
        assert "already in progress or failed" in str(exc)
    assert len(calls) == 1
