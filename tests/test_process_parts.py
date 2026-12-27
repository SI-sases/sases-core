from core.services.chat_projection import process_parts


def test_process_parts_unifies_legacy_sources():
    parts = process_parts(
        [{"seq": 1, "tool": "file_read", "status": "ok", "content": "x"}],
        [{"id": 9, "parent_run_id": 3, "status": "completed", "goal": "check"}],
        [{"run_id": 3, "step_id": "s1", "tool_id": "file_write", "target": "a.py"}],
        {"id": 3, "status": "running", "active": True, "goal": "root"},
    )
    assert [p["kind"] for p in parts] == ["step", "child", "approval", "turn"]
    assert parts[0]["tool"] == "file_read"
    assert parts[1]["run_id"] == 9
    assert parts[2]["tool_id"] == "file_write"
    assert parts[3]["id"] == 3 and parts[3]["active"] is True
