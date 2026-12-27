import core.db as db
from core.services import feedback_inbox_service, node_gap_service


def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "gaps.db"))
    monkeypatch.setattr(db, "_INIT_DONE", False)
    db.init_db()


def test_record_and_list_open_gap(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    gap = node_gap_service.record("owner", "g1", "缺少所需节点", conversation_id=7)
    assert gap["status"] == "open"
    rows = node_gap_service.list_open("owner", "g1")
    assert len(rows) == 1
    assert rows[0]["message"] == "缺少所需节点"


def test_gap_keeps_user_request_and_separates_different_requests(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    a = node_gap_service.record("owner", "g1", "缺少所需节点", requirement="添加立方体")
    b = node_gap_service.record("owner", "g1", "缺少所需节点", requirement="添加音乐节点")
    assert a["requirement"] == "添加立方体"
    assert b["feedback_id"] != a["feedback_id"]
    rows = node_gap_service.list_open("owner", "g1")
    assert {r["requirement"] for r in rows} == {"添加立方体", "添加音乐节点"}


def test_gap_creates_deduped_feedback(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    first = node_gap_service.record("owner", "g1", "缺少所需节点", conversation_id=7)
    second = node_gap_service.record("owner", "g1", "缺少所需节点", conversation_id=7)
    assert first["feedback_id"] > 0
    assert second["feedback_id"] == first["feedback_id"]
    rows = feedback_inbox_service.pending(conversation_id=7)
    assert len(rows) == 1
    assert rows[0]["source"] == "node_graph"


def test_gap_decision_is_persisted(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    gap = node_gap_service.record("owner", "g1", "缺少所需节点")
    out = node_gap_service.decide("owner", "g1", gap["id"], "compose_subgraph", "use two existing nodes")
    assert out["decision"] == "compose_subgraph"
    assert out["decision_note"] == "use two existing nodes"
    row = node_gap_service.list_open("owner", "g1")[0]
    assert row["decision"] == "compose_subgraph"


def test_invalid_gap_decision_rejected(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    gap = node_gap_service.record("owner", "g1", "缺少所需节点")
    try:
        node_gap_service.decide("owner", "g1", gap["id"], "invent_node")
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        assert "invalid" in str(exc)


def test_resolve_gap(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    gap = node_gap_service.record("owner", "g1", "缺少节点")
    assert node_gap_service.resolve("owner", gap["id"])
    assert node_gap_service.list_open("owner", "g1") == []
    assert not node_gap_service.resolve("owner", gap["id"])
