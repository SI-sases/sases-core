import asyncio
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load(ROOT / "harness_modules" / "feedback_inbox" / "main.py", "sases_feedback_inbox_tool")
from core.services import feedback_dispatch_service as dispatch


def test_feedback_tool_lists_and_resolves(monkeypatch):
    from core.services import feedback_inbox_service

    monkeypatch.setattr(feedback_inbox_service, "pending", lambda limit: [
        {"id": 1, "title": "a", "body": "x" * 3000, "status": "unread"},
    ])
    result = tool.run({"action": "list", "limit": 5})
    assert result["ok"] is True
    assert result["count"] == 1
    assert len(result["items"][0]["body"]) == 2000

    monkeypatch.setattr(feedback_inbox_service, "resolve", lambda fid: fid in (1, 2))
    result = tool.run({"action": "resolve", "ids": [1, 2]})
    assert result["ok"] is True
    assert result["resolved"] == [1, 2]

    monkeypatch.setattr(feedback_inbox_service, "mark_delivered", lambda ids: len(ids))
    result = tool.run({"action": "deliver", "ids": [1, 2]})
    assert result["ok"] is True and result["delivered_count"] == 2


def test_feedback_tool_handles_agent_feedback(monkeypatch):
    from core.services import agent_feedback_service

    monkeypatch.setattr(agent_feedback_service, "list_items",
                        lambda status=None, limit=100: [{"id": 7, "status": "open"}])
    monkeypatch.setattr(agent_feedback_service, "update_status",
                        lambda fid, status: fid == 7)
    listed = tool.run({"action": "list_agent"})
    assert listed["ok"] is True and listed["items"][0]["id"] == 7
    resolved = tool.run({"action": "resolve_agent", "ids": [7, 8]})
    assert resolved["ok"] is True and resolved["resolved"] == [7]


def test_feedback_tool_rejects_bulk_resolve(monkeypatch):
    result = tool.run({"action": "resolve", "ids": []})
    assert result["ok"] is False
    result = tool.run({"action": "resolve", "ids": list(range(51))})
    assert result["ok"] is False


def test_feedback_dispatch_noop_without_feedback(monkeypatch):
    monkeypatch.setattr(dispatch, "_count_unread", lambda: 0)
    monkeypatch.setattr(dispatch, "_count_open_agent_feedback", lambda: 0)
    monkeypatch.setattr(dispatch.feedback_inbox_service, "pending", lambda limit: [])
    result = asyncio.run(dispatch.run_feedback_triage({"user_id": 7}))
    assert result["ok"] is True
    assert result["skipped"] is True
    assert result["reason"] == "no_feedback"
