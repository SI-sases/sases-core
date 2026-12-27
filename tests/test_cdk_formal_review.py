import json

import pytest

import core.db as db
from core.services import (
    cdk_service,
    credit_ledger_service,
    credit_stake_service,
    node_graph_run_service,
    node_graph_service,
    node_kind_service,
    node_workspace_service,
)


def _graph():
    return {"nodes": [{"id": "out", "node_type": "si.output"}], "edges": []}


def _seed(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("SASES_NODE_WORKSPACE", str(tmp_path / "node_workspace"))
    db._INIT_DONE = False
    db.init_db()
    node_graph_service.ensure_schema()
    node_graph_run_service.ensure_schema()
    node_kind_service.ensure_schema()
    cdk_service.ensure_schema()
    credit_stake_service.ensure_schema()
    monkeypatch.setattr(node_workspace_service, "_sign_manifest", lambda m: {**m, "signature": "test"})
    with db.db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO users(id,username,password_hash,sases_id,credits) VALUES(1,'owner','x','sases_owner',100)"
        )
    credit_ledger_service.post_transfer("mint:test", "user:1", 100, "test", "seed")
    return "sases_owner"


def _add_graph(graph_uid, graph, finished="2026-01-01T00:01:00"):
    with db.db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO node_graphs(graph_uid,owner_sases_id,name,description,status,graph_json,version,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (graph_uid, "sases_owner", graph_uid, "", "draft", json.dumps(graph), 1,
             "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
        )
        cur.execute(
            "INSERT INTO node_graph_runs(run_id,graph_uid,user_id,status,result_json,created_at,finished_at) "
            "VALUES(?,?,?,?,?,?,?)",
            ("run_" + graph_uid, graph_uid, 1, "completed",
             json.dumps([{"ok": True, "final": True}]), "2026-01-01T00:00:00", finished),
        )


def test_cdk_create_redeem_and_exhaust(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    created = cdk_service.create_code("node_editor", max_uses=1, days=30)
    redeemed = cdk_service.redeem(1, created["code"])
    assert redeemed == {"ok": True, "feature": "node_editor"}
    assert cdk_service.user_flags(1)["node_editor"] is True
    with pytest.raises(ValueError, match="code exhausted"):
        cdk_service.redeem(1, created["code"])


def test_merchant_publish_pending_review_reject_releases_stake(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    graph_uid = "g_merchant_reject"
    _add_graph(graph_uid, _graph())
    result = node_workspace_service.publish_graph(
        "sases_owner", graph_uid, _graph(), name="Merchant Test", node_kind="merchant", stake_credits=10
    )
    node_uid = result["manifest"]["node_uid"]
    assert result["review_status"] == "pending"
    with db.db_cursor() as cur:
        assert cur.execute("SELECT status FROM node_graphs WHERE graph_uid=?", (graph_uid,)).fetchone()["status"] == "pending_review"
        assert cur.execute("SELECT status FROM node_reviews WHERE node_uid=?", (node_uid,)).fetchone()["status"] == "pending"
    assert credit_stake_service.has_active_stake(1, node_uid)
    assert node_uid in [r["node_uid"] for r in node_workspace_service.list_reviews("pending")]

    rejected = node_workspace_service.review_node(node_uid, "reject", "sases_admin", "test rejection")
    assert rejected["review_status"] == "rejected"
    assert not credit_stake_service.has_active_stake(1, node_uid)
    with db.db_cursor() as cur:
        assert cur.execute("SELECT status FROM node_graphs WHERE graph_uid=?", (graph_uid,)).fetchone()["status"] == "draft"
        assert cur.execute("SELECT status FROM node_reviews WHERE node_uid=?", (node_uid,)).fetchone()["status"] == "rejected"
    assert json.loads((node_workspace_service.user_dir("sases_owner") / "published" / (graph_uid + ".json")).read_text(encoding="utf-8"))["review_status"] == "rejected"


def test_merchant_publish_approved_keeps_stake_locked(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    graph_uid = "g_merchant_approve"
    _add_graph(graph_uid, _graph())
    result = node_workspace_service.publish_graph(
        "sases_owner", graph_uid, _graph(), name="Merchant Approve", node_kind="merchant", stake_credits=12
    )
    node_uid = result["manifest"]["node_uid"]
    approved = node_workspace_service.review_node(node_uid, "approve", "sases_admin", "test approval")
    assert approved["review_status"] == "approved"
    assert credit_stake_service.has_active_stake(1, node_uid)
    with db.db_cursor() as cur:
        assert cur.execute("SELECT status FROM node_graphs WHERE graph_uid=?", (graph_uid,)).fetchone()["status"] == "published"
        assert cur.execute("SELECT status FROM node_reviews WHERE node_uid=?", (node_uid,)).fetchone()["status"] == "approved"
    manifest = json.loads((node_workspace_service.user_dir("sases_owner") / "published" / (graph_uid + ".json")).read_text(encoding="utf-8"))
    assert manifest["review_status"] == "approved"


def test_user_publish_is_not_reviewed(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    graph_uid = "g_user_publish"
    _add_graph(graph_uid, _graph())
    result = node_workspace_service.publish_graph(
        "sases_owner", graph_uid, _graph(), name="User Test", node_kind="user"
    )
    assert result["review_status"] == "approved"
    with db.db_cursor() as cur:
        assert cur.execute("SELECT status FROM node_graphs WHERE graph_uid=?", (graph_uid,)).fetchone()["status"] == "published"
    assert result["manifest"]["node_uid"] not in [r["node_uid"] for r in node_workspace_service.list_reviews("all")]
