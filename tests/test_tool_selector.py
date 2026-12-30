from types import SimpleNamespace

from core.services.tool_selector import search_result_tool_ids, select_tool_ids


def _tool(mid, desc=""):
    return SimpleNamespace(module_id=mid, name=mid, description=desc, aliases=[])


def test_select_keeps_core_and_query_tool():
    tools = [
        _tool("file_read", "读取文件"),
        _tool("search_tools", "搜索扩展工具"),
        _tool("mobile_screenshot", "手机截图"),
        _tool("unrelated_tool", "无关工具"),
    ]
    selected = select_tool_ids("帮我截图并点击手机界面", tools, limit_extra=2)
    assert {"file_read", "search_tools", "mobile_screenshot"} <= selected
    assert "unrelated_tool" not in selected


def test_search_result_python_repr_and_truncation():
    msgs = [
        {"role": "assistant", "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "search_tools", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1",
         "content": "{'success': True, 'tools': [{'id': 'mobile_tap'}, {'id': 'screen_capture'}]}"},
    ]
    assert search_result_tool_ids(msgs, 0) == {"mobile_tap", "screen_capture"}
    msgs[1]["content"] = "... {'id': 'mobile_tap'}, {'id': 'screen_capture'}"
    assert search_result_tool_ids(msgs, 0) == {"mobile_tap", "screen_capture"}
