import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("subagent_tool", ROOT / "harness_modules" / "subagent" / "main.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_file_context_uses_lines(tmp_path):
    p = tmp_path / "log.txt"
    p.write_text("one\ntwo\nthree\n", encoding="utf-8")
    out = mod._format_context([{"type": "file", "path": str(p), "lines": "2-3"}])
    assert "two" in out and "three" in out
    assert "one" not in out


def test_sensitive_file_is_skipped(tmp_path):
    p = tmp_path / ".env"
    p.write_text("SECRET=1\n", encoding="utf-8")
    out = mod._format_context([{"type": "file", "path": str(p)}])
    assert "skipped" in out.lower()


def test_parse_structured_result():
    data = mod._parse_structured('{"summary":"ok","findings":[1]}', {"summary": "string"})
    assert data["summary"] == "ok"
    assert mod._parse_structured("not json", {"summary": "string"}) is None


def test_validate_result_schema():
    assert mod._validate_schema({"summary": "ok"}, {"summary": "string"}) == []
    errors = mod._validate_schema({"summary": 1}, {"summary": "string"})
    assert errors and errors[0].startswith("type:summary")
    assert mod._validate_schema({}, {"summary": "string"}) == ["missing:summary"]


def test_subagent_roles_are_read_only():
    assert mod._role_spec("log_analyst")["tools"] == ["file_read", "grep_code", "dir_tree"]
    assert mod._role_spec("code_reviewer") is not None
    assert mod._role_spec("unknown") is None


def test_child_prompt_and_default_schema_do_not_allow_nested_subagents(monkeypatch):
    import core.db as db
    from core.services.agent_loop import _role_identity, _tool_schemas

    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, *args):
            return self

        def fetchone(self):
            return {"role": "child", "parent_run_id": 1}

    monkeypatch.setattr(db, "db_cursor", lambda commit=False: _Cur())
    assert "不要调度其他子 AGI" in _role_identity(7)
    names = {x["function"]["name"] for x in _tool_schemas(
        allowed_tool_ids=["file_read", "grep_code", "dir_tree", "adapter_list"],
        profile="sub")}
    assert "subagent" not in names


def test_child_step_and_token_budget_is_role_bounded():
    assert mod._step_budget({}, None) == (8, 120000)
    assert mod._step_budget({}, "code_reviewer") == (12, 180000)
    assert mod._step_budget({}, "tester") == (10, 150000)
    assert mod._step_budget({"max_steps": 100}, "tester")[0] == mod.HARD_MAX_STEPS


def test_child_tool_grant_is_explicit_and_read_only():
    assert mod._child_tool_grant(None, None) == [
        "file_read", "grep_code", "dir_tree", "adapter_list"]
    granted = mod._child_tool_grant(
        {"tools": ["mobile.get_state", "web.fetch", "file_write", "screen_agent"]}, None)
    assert granted == ["mobile_get_state", "web_fetch"]
    assert mod._child_tool_grant({"tools": ["file_read"]}, None) == ["file_read"]
