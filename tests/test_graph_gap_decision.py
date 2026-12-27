import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "graph_patch_tool", ROOT / "harness_modules" / "graph_patch" / "main.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class _Cur:
    def __init__(self):
        self.n = 0

    def execute(self, *args):
        pass

    def fetchone(self):
        self.n += 1
        return {"sases_id": "owner"} if self.n == 1 else None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_graph_patch_gap_decide_is_not_a_graph_write(monkeypatch):
    import core.db as db
    from core.services import node_graph_service, node_gap_service

    monkeypatch.setattr(mod, "get_current", lambda: {"user_id": 1})
    monkeypatch.setattr(db, "db_cursor", lambda commit=False: _Cur())
    monkeypatch.setattr(node_graph_service, "get_graph",
                        lambda owner, uid: {"version": 3, "graph": {"nodes": [], "edges": []}})
    seen = []

    def decide(owner, uid, gap_id, decision, note):
        seen.append((owner, uid, gap_id, decision, note))
        return {"id": gap_id, "decision": decision, "note": note}

    monkeypatch.setattr(node_gap_service, "decide", decide)
    out = mod.run({"graph_uid": "g1", "ops": [
        {"op": "gap_decide", "gap_id": 7, "decision": "existing_node", "note": "use catalog"}]})
    assert out["success"] is True
    assert out["graph_version"] == 3
    assert seen == [("owner", "g1", 7, "existing_node", "use catalog")]
    assert out["gap_decisions"][0]["decision"] == "existing_node"
