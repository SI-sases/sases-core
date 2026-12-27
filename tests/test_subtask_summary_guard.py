from core.services.agent_loop import _strip_stale_subtask_summary


def test_no_child_run_drops_fabricated_summary():
    text = (
        "分析结果\n\n"
        "## 子任务汇总\n\n"
        "| 子 run | 目标 | 结论 | 失败原因 |\n"
        "| --- | --- | --- | --- |\n"
        "| 子任务 1 | 排查 | 工具返回 `[tool result unavailable]` | 无 |\n\n"
        "---\n\n"
        "## 一、结论\n"
        "实际结论在这里。"
    )
    out = _strip_stale_subtask_summary(text, 0)
    assert "子任务汇总" not in out
    assert "tool result unavailable" not in out
    assert "实际结论在这里" in out


def test_real_child_run_keeps_summary():
    text = "## 子任务汇总\n\n| 子 run | 目标 | 结论 |\n|---|---|---|\n| #1070 | 排查 | 无结果 |"
    assert _strip_stale_subtask_summary(text, 1) == text
