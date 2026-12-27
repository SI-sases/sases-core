import json
import sqlite3

from agi import agents, feedback, incidents


def test_feedback_groups_items(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "agi.db"))
    aid = agents.spawn(conn, "local", {"goal": "g"}, name="g", goal="g")
    agents.finish(conn, aid, "failed", {"ok": False, "error": "selector"})
    incidents.create(conn, aid, "local", "g", "selector")
    data = feedback.summary(conn)
    assert data["failed"] == 1
    assert "失败任务" in data["message"]
    conn.close()


def test_feedback_outbox_idempotent_and_ack(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "agi.db"))
    aid = agents.spawn(conn, "local", {"goal": "g"}, name="g", goal="g")
    agents.finish(conn, aid, "failed", {"ok": False, "error": "selector"})
    iid = incidents.create(conn, aid, "local", "g", "selector")
    first = feedback.publish(conn, incident_id=iid)
    second = feedback.publish(conn, incident_id=iid)
    assert first == second
    items = feedback.pending(conn, "dsh")
    assert len(items) == 1
    feedback.ack(conn, [items[0]["id"]])
    assert feedback.pending(conn, "dsh") == []
    conn.close()


def test_node_report_enters_dsh_pending(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "agi.db"))
    fid = feedback.report(conn, "node-B", "node unhealthy", "critical", "node:node-B:health")
    assert fid
    assert feedback.report(conn, "node-B", "node unhealthy", "critical", "node:node-B:health") == fid
    items = feedback.pending(conn, "dsh")
    assert len(items) == 1 and items[0]["severity"] == "critical"
    conn.close()


def test_node_report_preserves_subagent_envelope(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "agi.db"))
    try:
        envelope = {"status": "failed", "errors": ["selector"], "evidence": [{"path": "x"}]}
        fid = feedback.report(
            conn, "node-A", "subagent failed", "high", "sub:test",
            task_id="5", agent_id="sub-1", parent_run_id="4", envelope=envelope)
        assert fid
        items = feedback.pending(conn, "dsh")
        assert len(items) == 1
        item = items[0]
        assert item["task_id"] == "5"
        assert item["agent_id"] == "sub-1"
        assert item["parent_run_id"] == "4"
        assert json.loads(item["envelope_json"]) == envelope
    finally:
        conn.close()


def test_feedback_summary_counts_all_pending(tmp_path):
    from agi import approvals
    conn = sqlite3.connect(str(tmp_path / "agi.db"))
    try:
        for i in range(7):
            approvals.create(conn, "backlog.execute", {"i": i}, "pending task", risk="high")
        data = feedback.summary(conn)
        assert data["pending"] == 7
        assert data["pending_oldest_age_hours"] >= 0
    finally:
        conn.close()
