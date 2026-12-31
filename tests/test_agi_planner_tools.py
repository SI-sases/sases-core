from agi import planner
from agi.tools import build_default_registry


def test_planner_ranks_tools_and_keeps_baseline():
    registry = build_default_registry()
    tools = planner._registry_tools(registry)
    assert len(tools) == 59
    for goal in ("读取 README 文件", "检查浏览器页面并点击按钮", "查看手机界面"):
        selected = planner._rank_tools(goal, tools, 26)
        ids = [tool["id"] for tool in selected]
        assert len(selected) == 26
        assert "fs" in ids
        assert "document.read" in ids
        assert len(ids) == len(set(ids))
    browser_ids = [tool["id"] for tool in planner._rank_tools(
        "检查浏览器页面并点击按钮", tools, 26)]
    assert "browser.open" in browser_ids
    mobile_ids = [tool["id"] for tool in planner._rank_tools("查看手机界面", tools, 26)]
    assert any(tool_id.startswith("mobile.") for tool_id in mobile_ids)


def test_planner_prompt_is_bounded():
    registry = build_default_registry()
    tools = planner._registry_tools(registry)
    selected = planner._rank_tools("读取 README 文件", tools, 26)
    full_prompt = planner._planner_prompt("读取 README 文件", tools, 5)
    selected_prompt = planner._planner_prompt("读取 README 文件", selected, 5)
    assert len(selected_prompt) < len(full_prompt) * 0.65
