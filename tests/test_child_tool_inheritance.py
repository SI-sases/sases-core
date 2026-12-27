from core.services.agent_loop import _restrict_child_tasks


def test_child_tasks_default_to_parent_tools():
    tasks = [{"goal": "read"}]
    out = _restrict_child_tasks(tasks, ["file_read", "grep_code"])
    assert out[0]["tools"] == ["file_read", "grep_code"]


def test_child_tasks_cannot_expand_parent_tools():
    tasks = [{"goal": "read", "tools": ["file_read", "shell_run"]}]
    out = _restrict_child_tasks(tasks, ["file_read"])
    assert out[0]["tools"] == ["file_read"]


def test_unrestricted_parent_keeps_task_tools():
    tasks = [{"goal": "read", "tools": ["file_read"]}]
    out = _restrict_child_tasks(tasks, None)
    assert out[0]["tools"] == ["file_read"]
