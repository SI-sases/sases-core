"""Small deterministic tool selector for SASES agent runs.

Only a bounded set of tool schemas is sent to the model up front.  The agent can
discover more through the existing ``search_tools`` tool; the loop adds those
schemas for the following model turn.  This is intentionally lightweight and
uses no extra model call.
"""
from __future__ import annotations

import ast
import json
import re

CORE_HARNESS_IDS = frozenset({
    "file_read", "file_write", "file_replace_range", "dir_tree", "grep_code",
    "run_python", "search_tools", "web_fetch", "http_download", "app_launch",
    "verify_syntax", "verify_ui", "subagent", "todo_write",
})

_CJK = re.compile(r"[\u4e00-\u9fff]+")
_WORDS = re.compile(r"[a-zA-Z0-9_]{2,}")
_STOP = {"这个", "一个", "当前", "请帮", "帮我", "可以", "需要", "使用", "然后", "如果", "以及", "一下", "问题", "执行", "文件"}
_ALIASES = {
    "手机": ("mobile",),
    "移动端": ("mobile",),
    "桌面": ("screen", "input", "window"),
    "屏幕": ("screen",),
    "截图": ("screen_capture", "mobile_screenshot"),
    "点击": ("click", "tap", "screen_click", "mobile_tap"),
    "输入": ("input", "type", "paste", "mobile_input"),
    "浏览器": ("browser", "web"),
    "网页": ("web", "browser"),
    "链接": ("web", "browser", "http"),
    "下载": ("download", "http_download"),
    "节点": ("graph",),
    "图": ("graph",),
    "测试": ("test_run", "verify"),
    "验证": ("verify",),
    "git": ("git_ops",),
    "代码": ("grep", "read", "write", "run_python"),
    "文档": ("read_user_doc", "file_read"),
    "窗口": ("window_focus", "screen"),
    "音频": ("audio",),
    "图片": ("image", "screen"),
}


def _terms(text: str) -> set[str]:
    s = str(text or "").lower()
    terms = set(_WORDS.findall(s))
    for seq in _CJK.findall(s):
        if len(seq) <= 8:
            terms.add(seq)
        for i in range(max(0, len(seq) - 1)):
            terms.add(seq[i:i + 2])
    for key, aliases in _ALIASES.items():
        if key in s:
            terms.update(aliases)
    return {x for x in terms if x and x not in _STOP}


def _score(tool, terms: set[str], query: str) -> int:
    uid = str(getattr(tool, "module_id", "") or "").lower()
    name = str(getattr(tool, "name", "") or "").lower()
    desc = str(getattr(tool, "description", "") or "").lower()
    aliases = " ".join(str(x) for x in (getattr(tool, "aliases", []) or [])).lower()
    hay = uid + " " + name + " " + desc + " " + aliases
    score = 0
    for term in terms:
        if term in uid:
            score += 7
        elif term in name:
            score += 6
        elif term in desc or term in aliases:
            score += 3
    if query and query.lower() in hay:
        score += 10
    return score


def select_tool_ids(goal: str, tools: list, limit_extra: int = 6,
                    extra_ids: list[str] | set[str] | None = None) -> set[str]:
    """Return core tools + the most relevant tools for this goal."""
    by_id = {str(getattr(t, "module_id", "") or ""): t for t in (tools or [])}
    selected = {x for x in CORE_HARNESS_IDS if x in by_id}
    if extra_ids:
        selected.update(str(x) for x in extra_ids if str(x) in by_id)
    terms = _terms(goal)
    query = str(goal or "").strip()
    ranked = sorted((t for t in tools or [] if getattr(t, "module_id", "")),
                    key=lambda t: (_score(t, terms, query), str(getattr(t, "module_id", ""))),
                    reverse=True)
    added = 0
    for tool in ranked:
        uid = str(getattr(tool, "module_id", "") or "")
        if not uid or uid in selected:
            continue
        if _score(tool, terms, query) <= 0:
            continue
        selected.add(uid)
        added += 1
        if added >= max(0, int(limit_extra)):
            break
    return selected


def select_mcp_entries(goal: str, entries: list[dict], limit: int = 8) -> list[dict]:
    """Bound external MCP schemas by relevance; never inject a whole server."""
    items = list(entries or [])
    if len(items) <= max(0, int(limit)):
        return items
    terms = _terms(goal)
    query = str(goal or "").strip().lower()

    def score(item):
        hay = (str(item.get("name") or "") + " " + str(item.get("description") or "")).lower()
        value = sum(4 for t in terms if t in hay)
        if query and query in hay:
            value += 8
        return value

    return sorted(items, key=lambda x: (score(x), str(x.get("name") or "")), reverse=True)[:max(0, int(limit))]


def search_result_tool_ids(messages: list, start: int = 0) -> set[str]:
    """Collect ids returned by search_tools results in this run only."""
    names = {}
    for m in messages or []:
        for call in (m.get("tool_calls") or []):
            fn = (call or {}).get("function") or {}
            cid = (call or {}).get("id")
            if cid:
                names[str(cid)] = str(fn.get("name") or "")
    out: set[str] = set()
    for m in (messages or [])[max(0, int(start)):]:
        if m.get("role") != "tool" or names.get(str(m.get("tool_call_id")) ) != "search_tools":
            continue
        text = str(m.get("content") or "{}")
        try:
            data = json.loads(text)
        except Exception:
            try:
                data = ast.literal_eval(text)
            except Exception:
                # Tool results may be truncated by the loop (4000 chars) and
                # therefore no longer be valid Python/JSON literals.  Recover
                # the ids that are still present; the next search can load the
                # rest.
                out.update(re.findall(r"""["']id["']\s*:\s*["']([A-Za-z0-9_.-]+)["']""", text))
                continue
        if isinstance(data, dict):
            for item in (data.get("tools") or []):
                if isinstance(item, dict) and item.get("id"):
                    out.add(str(item.get("id")))
    return out
