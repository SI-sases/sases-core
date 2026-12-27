from core.services.agent_runtime import _parse_structured_result, _child_failure


def test_parse_fenced_child_json():
    text = """done

```json
{"status":"completed","summary":"ok","evidence":["a.py:1"],"artifacts":["out.txt"],"next_actions":[]}
```
"""
    data = _parse_structured_result(text)
    assert data["status"] == "completed"
    assert data["summary"] == "ok"
    assert data["evidence"] == ["a.py:1"]
    assert data["artifacts"] == ["out.txt"]


def test_child_failure_detects_structured_failed_status():
    result = {
        "status": "completed",
        "loop": {"content": '{"status":"failed","error_code":"E_TOOL","summary":"missing"}', "status": "completed"},
    }
    assert "missing" in _child_failure(result)


def test_plain_text_child_result_still_supported():
    assert _parse_structured_result("plain result") == {}
    assert _child_failure({"status": "failed", "error": "boom"}) == "boom"
