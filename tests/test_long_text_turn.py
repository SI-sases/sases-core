from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.services.message import send


def test_long_user_text_is_preserved_with_quote():
    content = "长内容开始\n" + ("A" * 20000) + "\n长内容结束"
    quoted = "引用内容" * 2000
    merged = send._compose_quoted_content(content, quoted)
    assert content in merged
    assert merged.startswith("【引用消息】")
    assert "【用户消息】" in merged
