from core.services.delegation_policy_service import is_delegation_correction


def test_primary_chinese_correction_is_captured():
    assert is_delegation_correction(
        "以后你和子AGI交互时遇到的问题应该自己解决，不要让我来协调"
    )


def test_chinese_self_handle_correction_is_captured():
    assert is_delegation_correction("和子AGI交互应该自己解决某某问题")
    assert is_delegation_correction("以后不要派子AGI，你自己处理")


def test_unrelated_task_is_not_captured():
    assert not is_delegation_correction("帮我查看这个文件里的错误")


def test_default_prompt_includes_capability_fallback():
    from core.services import delegation_policy_service

    text = delegation_policy_service.prompt_for(0, 0)
    assert "子 AGI 是可选工具" in text
    assert "E_PERMISSION" in text
    assert "系统反馈" in text
