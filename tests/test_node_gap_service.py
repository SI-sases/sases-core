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


def test_gap_creates_deduped_feedback(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    first = node_gap_service.record("owner", "g1", "缺少所需节点", conversation_id=7)
    second = node_gap_service.record("owner", "g1", "缺少所需节点", conversation_id=7)
    assert first["feedback_id"] > 0
    assert second["feedback_id"] == first["feedback_id"]
    rows = feedback_inbox_service.pending(conversation_id=7)
    assert len(rows) == 1
    assert rows[0]["source"] == "node_graph"


def test_resolve_gap(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    gap = node_gap_service.record("owner", "g1", "缺少节点")
    assert node_gap_service.resolve("owner", gap["id"])
    assert node_gap_service.list_open("owner", "g1") == []
    assert not node_gap_service.resolve("owner", gap["id"])
