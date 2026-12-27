import core.db as db
from core.services import feedback_inbox_service


def test_inbox_dedupes_and_triages_subagent(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "fb.db"))
    first = feedback_inbox_service.add(
        source="subagent", severity="P1", title="child failed",
        body="timeout", dedupe_key="subagent:event-1")
    assert first
    feedback_inbox_service.add(
        source="subagent", severity="P1", title="child failed",
        body="timeout", dedupe_key="subagent:event-1")
    items = feedback_inbox_service.pending(limit=10)
    assert len(items) == 1
    assert items[0]["owner"] == "main_agi"
    assert items[0]["category"] == "execution"


def test_inbox_triages_hive_to_dsh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "fb2.db"))
    feedback_inbox_service.add(
        source="hive", severity="P0", title="ledger mismatch",
        body="pending", dedupe_key="hive:1")
    items = feedback_inbox_service.pending(limit=10)
    assert len(items) == 1
    assert items[0]["owner"] == "dsh"
    assert items[0]["category"] == "hive"

def test_pending_text_does_not_consume_agent_feedback_directly(tmp_path, monkeypatch):
    import sqlite3
    from core.api_routes import agi_routes
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "fb3.db"))
    conn = sqlite3.connect(str(tmp_path / "fb3.db"))
    conn.executescript("""
    CREATE TABLE agent_feedback(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER,
      child_run_id INTEGER, role TEXT, failure_type TEXT, severity TEXT, evidence TEXT,
      root_cause TEXT, proposal TEXT, status TEXT DEFAULT 'open', created_at TEXT, updated_at TEXT);
    INSERT INTO agent_feedback(run_id,role,failure_type,severity,evidence,root_cause,proposal,status)
      VALUES (1,'child','child_failure','P1','{}','LEGACY_AGENT_FEEDBACK','p','open');
    """)
    conn.commit(); conn.close()
    feedback_inbox_service.add(source="subagent", severity="P1", title="INBOX_EVENT",
                               body="INBOX_BODY", dedupe_key="subagent:test")
    monkeypatch.setattr(agi_routes, "_main_request",
                        lambda method, path, payload=None: {"items": []})
    text = agi_routes._pending_feedback_text(limit=8)
    assert "INBOX_EVENT" in text
    assert "LEGACY_AGENT_FEEDBACK" not in text


def test_grouped_recent_aggregates_source_and_severity(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "fb4.db"))
    for i in range(3):
        feedback_inbox_service.add(source="run_trace", severity="P1", title=f"run {i}",
                                   body="failed", dedupe_key=f"trace:{i}")
    feedback_inbox_service.add(source="node_graph", severity="P1", title="graph fail",
                               body="node failed", dedupe_key="graph:1")
    groups = feedback_inbox_service.grouped_recent(limit=10)
    assert len(groups) == 2
    run_group = next(g for g in groups if g["source"] == "run_trace")
    assert run_group["count"] == 3
    assert "×3" in run_group["title"]
    assert run_group["owner"] == "main_agi"
    assert run_group["category"] == "execution"
