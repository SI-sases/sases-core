from core.services.intent_service import classify_session_intent


def test_short_session_control_commands_are_recognized():
    assert classify_session_intent("继续") == "resume"
    assert classify_session_intent("暂停任务") == "pause"
    assert classify_session_intent("取消任务") == "cancel"
    assert classify_session_intent("进度") == "query"


def test_long_task_instruction_is_not_intercepted_as_session_control():
    text = ("实现 Chat 过程 UI：读取 SSE，处理会话切换，final 后不要继续显示流；"
            "完成后报告改动。")
    assert classify_session_intent(text) is None
