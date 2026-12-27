"""Workspace file-reference discovery for SASES chat and node editor.

Only paths are returned. File contents are read later by the executing agent's
normal file_read/fs.read tool, matching DSH's @file semantics.
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from ..db import db_cursor

_ROOT = Path(
    os.environ.get("SASES_FILE_REFERENCE_ROOT", "").strip()
    or Path(__file__).resolve().parents[2]
).resolve()

_EXCLUDED_DIRS = {
    ".git", "node_modules", "venv", "venv312", ".venv", "python312",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".gradle", ".backups",
    "backups", "archive", "training_data", "seeds", "data", "logs",
    "screenshots", "dist", "dist_onedir", "downloads", "build", "out",
    "coverage", "target", ".cache", "_profile", ".checkpoints",
    "local-prototype", "bge-small-zh-onnx", "models",
}
_SENSITIVE_NAMES = {
    "users.db", "agi.token", "agi.fleet.token", "desktop.token",
    "secret_key", "api_key_encryption", "client_config.json",
    "client_seed.json", "node_identity.json", "desktop_command_agent.json",
}
_SENSITIVE_SUFFIXES = (
    ".db", ".sqlite", ".sqlite3", ".token", ".key", ".pem", ".crt",
    ".p12", ".pfx", ".bin", ".bak",
)
_MAX_ENTRIES = 20000
_MAX_RESULTS = 20
_CACHE_TTL = 15.0
_index_cache: dict[str, tuple[float, list[tuple[str, str, str]]]] = {}
_index_lock = threading.Lock()


def root() -> Path:
    return _ROOT


def _is_sensitive_name(name: str) -> bool:
    low = name.lower()
    return (
        low in _SENSITIVE_NAMES
        or ".env" in low
        or low.startswith("users.db")
        or low.startswith("secret_key")
        or low.startswith("api_key_encryption")
        or ".bak" in low
        or ".db" in low
        or ".sqlite" in low
        or low.endswith(_SENSITIVE_SUFFIXES)
    )


def _is_excluded_dir(name: str) -> bool:
    low = name.lower()
    return low in _EXCLUDED_DIRS or low.startswith("build_")


def _walk_index() -> list[tuple[str, str, str]]:
    """Return bounded (relative path, kind, basename) entries under the workspace."""
    rows: list[tuple[str, str, str]] = []
    for dirpath, dirnames, filenames in os.walk(_ROOT, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if not _is_excluded_dir(d)
            and not os.path.islink(os.path.join(dirpath, d))
        )
        if dirpath != str(_ROOT):
            rel_dir = os.path.relpath(dirpath, _ROOT).replace("\\", "/")
            rows.append((rel_dir, "directory", os.path.basename(dirpath)))
        for filename in sorted(filenames):
            if len(rows) >= _MAX_ENTRIES:
                break
            if _is_sensitive_name(filename):
                continue
            full = os.path.join(dirpath, filename)
            if os.path.islink(full):
                continue
            rel = os.path.relpath(full, _ROOT).replace("\\", "/")
            rows.append((rel, "file", filename))
        if len(rows) >= _MAX_ENTRIES:
            break
    return rows


def _get_index() -> list[tuple[str, str, str]]:
    key = str(_ROOT)
    now = time.monotonic()
    with _index_lock:
        cached = _index_cache.get(key)
        if cached and now - cached[0] < _CACHE_TTL:
            return cached[1]
    rows = _walk_index()
    with _index_lock:
        _index_cache[key] = (now, rows)
    return rows


def _upload_titles() -> dict[str, str]:
    try:
        with db_cursor() as cur:
            cur.execute("SELECT stored_path, original_name FROM attachments")
            return {
                os.path.basename(str(r["stored_path"] or "")): str(r["original_name"] or "")
                for r in cur.fetchall()
            }
    except Exception:
        return {}


def _item(rel: str, kind: str, basename: str, titles: dict[str, str]) -> dict:
    title = basename
    if rel.startswith("uploads/"):
        title = titles.get(basename) or basename
    return {"path": rel, "kind": kind, "name": title, "title": title}


def _children(directory: Path, prefix: str, titles: dict[str, str]) -> list[dict]:
    try:
        directory = directory.resolve()
        if os.path.commonpath([
            os.path.normcase(str(_ROOT)), os.path.normcase(str(directory))
        ]) != os.path.normcase(str(_ROOT)):
            return []
        entries = list(os.scandir(directory))
    except (OSError, ValueError):
        return []
    out: list[dict] = []
    low_prefix = prefix.lower()
    for entry in sorted(entries, key=lambda e: e.name.lower()):
        if entry.is_symlink():
            continue
        if entry.is_dir(follow_symlinks=False):
            if _is_excluded_dir(entry.name):
                continue
            if low_prefix and not entry.name.lower().startswith(low_prefix):
                continue
            rel = os.path.relpath(entry.path, _ROOT).replace("\\", "/")
            out.append(_item(rel, "directory", entry.name, titles))
        elif entry.is_file(follow_symlinks=False):
            if _is_sensitive_name(entry.name):
                continue
            if low_prefix and not entry.name.lower().startswith(low_prefix):
                continue
            rel = os.path.relpath(entry.path, _ROOT).replace("\\", "/")
            out.append(_item(rel, "file", entry.name, titles))
    return out


def _score(path: str, name: str, kind: str, query: str) -> int:
    q = query.lower()
    p = path.lower()
    n = name.lower()
    if n == q:
        score = 1000
    elif n.startswith(q):
        score = 900 - min(len(n), 80)
    elif q in n:
        score = 700 - n.find(q)
    elif p.startswith(q):
        score = 600 - min(len(p), 80)
    elif q in p:
        score = 500 - p.find(q)
    else:
        # bounded subsequence score
        it = iter(p)
        if not all(ch in it for ch in q):
            return 0
        score = 100 - min(len(p), 80)
    if kind == "directory":
        score += 25
    return score


def list_mentions(query: str = "", limit: int = _MAX_RESULTS) -> dict:
    """Return path-only completion candidates. Never reads file contents."""
    q = str(query or "").strip().replace("\\", "/")
    limit = max(1, min(int(limit or _MAX_RESULTS), 50))
    titles = _upload_titles()
    if q and (".." in q.split("/") or q.startswith("/") or re.match(r"^[A-Za-z]:", q)):
        return {"ok": True, "items": [], "truncated": False}

    if not q:
        out = _children(_ROOT, "", titles)[:limit]
        return {"ok": True, "items": out, "truncated": len(out) >= limit}

    if "/" in q:
        parts = [p for p in q.split("/") if p not in ("", ".")]
        ends_with_slash = q.endswith("/")
        parent_parts = parts if ends_with_slash else parts[:-1]
        prefix = "" if ends_with_slash else parts[-1]
        try:
            parent = _ROOT.joinpath(*parent_parts).resolve()
        except (OSError, ValueError):
            return {"ok": True, "items": [], "truncated": False}
        out = _children(parent, prefix, titles)[:limit]
        return {"ok": True, "items": out, "truncated": len(out) >= limit}

    scored = []
    for path, kind, basename in _get_index():
        score = _score(path, basename, kind, q)
        if score:
            scored.append((score, path, kind, basename))
    scored.sort(key=lambda x: (-x[0], x[1]))
    out = [
        _item(path, kind, basename, titles)
        for _score_value, path, kind, basename in scored[:limit]
    ]
    return {"ok": True, "items": out, "truncated": len(scored) > limit}


def _reference_path_ok(raw: str) -> bool:
    raw = str(raw or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return False
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts or any(
        p == ".." or _is_excluded_dir(p) or _is_sensitive_name(p)
        for p in parts
    ):
        return False
    try:
        target = _ROOT.joinpath(*parts).resolve()
        root_path = _ROOT.resolve()
        if os.path.commonpath([
            os.path.normcase(str(root_path)), os.path.normcase(str(target))
        ]) != os.path.normcase(str(root_path)):
            return False
        return target.exists()
    except (OSError, ValueError):
        return False


def normalize_file_references(references):
    """Drop forged file references outside the workspace or in sensitive paths."""
    if not isinstance(references, list):
        return references
    out = []
    for ref in references:
        if not isinstance(ref, dict):
            continue
        if str(ref.get("type") or "").lower() != "file":
            out.append(ref)
            continue
        raw = str(ref.get("path") or ref.get("title") or "").replace("\\", "/").strip()
        if not _reference_path_ok(raw):
            continue
        clean = dict(ref)
        clean["type"] = "file"
        clean["path"] = raw
        out.append(clean)
    return out


def reference_instruction(references) -> str:
    """Prompt fragment for file references; paths are read by the normal file tool."""
    try:
        has_file = any(
            isinstance(ref, dict) and str(ref.get("type") or "").lower() == "file"
            for ref in (references or [])
        )
    except Exception:
        has_file = False
    if not has_file:
        return ""
    return (
        "\n\n【文件引用】用户用 @path 指定了工作区文件。相对路径从 SASES 工作区根解析；"
        "请先用 file_read/fs.read 读取文件内容，再解释或修改；不要声称已检查尚未读取的文件。"
        "选中路径本身不包含文件内容。"
    )
