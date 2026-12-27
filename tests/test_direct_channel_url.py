from core.services.message.direct_channel import local_path_intent


def test_url_is_not_local_path():
    assert local_path_intent("打开 https://platform.deepseek.com/") is None


def test_windows_path_still_detected():
    out = local_path_intent(r"读一下 C:\\work\\sases\\AGENTS.md")
    assert out and out["tool"] == "file_read"


def test_complex_question_with_paths_is_not_direct():
    from core.services.message.direct_channel import is_complex_local_path
    prompt = (
        r"根据图片上的内容、结合C:\work\sases\docs\whitepaper"
        r"这个路径下的白皮书、现在需要推广sases这个项目、要怎么做、再给我详细方案"
    )
    assert is_complex_local_path(prompt) is True
    assert local_path_intent(prompt) is None
