import core.db as db
from core.services import node_workspace_service


def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "preflight.db"))
    monkeypatch.setattr(db, "_INIT_DONE", False)
    db.init_db()


def test_publish_preflight_reports_blockers_without_writing(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    result = node_workspace_service.publish_preflight("owner", "g1", {})
    assert result["ok"] is False
    assert result["blockers"]
    assert "节点项目为空" in result["blockers"][0]
    assert result["content_hash"]


def test_publish_preflight_includes_graph_and_run_shape(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    with db.db_cursor(commit=True) as cur:
        cur.execute("CREATE TABLE node_graphs(owner_sases_id TEXT, graph_uid TEXT, updated_at TEXT)")
    result = node_workspace_service.publish_preflight(
        "owner", "g1", {"nodes": [{"id": "out", "node_type": "si.output"}], "edges": []})
    assert result["ok"] is False
    assert result["graph_uid"] == "g1"
    assert "latest_run" in result
    assert "blockers" in result
