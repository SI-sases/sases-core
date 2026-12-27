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


def test_pending_review_attempt_bypasses_replay_and_tracks_review(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    calls = []

    def fake(*args, **kwargs):
        calls.append(args)
        return {"manifest": {"node_uid": "u.test.g1"}, "review_status": "pending"}

    monkeypatch.setattr(node_workspace_service, "_publish_graph_impl", fake)
    first = node_workspace_service.publish_graph(
        "owner", "g1", {"nodes": []}, idempotency_key="key-review")
    assert first["review_status"] == "pending"
    with db.db_cursor() as cur:
        row = cur.execute(
            "select status,result_json from node_publish_attempts where idempotency_key='key-review'"
        ).fetchone()
    assert row["status"] == "pending_review"
    replay = node_workspace_service.publish_graph(
        "owner", "g1", {"nodes": []}, idempotency_key="key-review")
    assert replay["idempotent_replay"] is True
    assert len(calls) == 1
    node_workspace_service._mark_publish_attempts_for_review("owner", "g1", "approved")
    with db.db_cursor() as cur:
        row = cur.execute(
            "select status,result_json from node_publish_attempts where idempotency_key='key-review'"
        ).fetchone()
    assert row["status"] == "approved"
    assert '"review_status": "approved"' in row["result_json"]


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
