# core/services/agent_policy.py
# -*- coding: utf-8 -*-
"""A1: agent loop 的策略钩子（审批/检查点/轨迹）。"""
import os
WRITE_TOOLS = {"file_write", "smart_edit", "file_replace_range", "delete_block",
               "split_block", "git_ops"}
NETWORK_TOOLS = {"web_fetch", "api_call", "http_download", "http_async", "ssh_exec"}
_HIGH_RISK_TOOLS = {"delete_block", "split_block", "git_ops", "ssh_exec"}


def _is_high_risk(tool, args):
    import os
    if tool in _HIGH_RISK_TOOLS:
        return True
    if tool == "run_python":
        code = str((args or {}).get("code") or "")
        return any(x in code for x in ("os.remove", "shutil.rmtree", "rm -rf",
                                       "unlink(", "DROP TABLE", "DELETE FROM"))
    if tool not in WRITE_TOOLS or not isinstance(args, dict):
        return False
    fp = str(args.get("file_path") or "")
    if not fp:
        return True
    root = os.path.realpath(os.getcwd())
    real = os.path.realpath(fp)
    try:
        rel = os.path.relpath(real, root).replace("\\", "/")
    except Exception:
        return True
    if rel.startswith("..") or os.path.isabs(rel):
        return True
    if any(rel == x or rel.startswith(x + "/") for x in
           ("core", "scripts", "launcher", "build_portable", ".git")):
        return True
    if rel in ("app_full.py", "requirements.txt", "users.db", ".env") or "secret" in rel.lower():
        return True
    return False






def _safe_write_path(fp):
    import os
    fp = str(fp or "").strip()
    if not fp:
        return False
    root = os.path.realpath(os.getcwd())
    real = os.path.realpath(fp)
    try:
        rel = os.path.relpath(real, root).replace("\\", "/")
    except Exception:
        return False
    if rel.startswith("..") or os.path.isabs(rel):
        return False
    if any(rel == x or rel.startswith(x + "/") for x in
           ("core", "scripts", "launcher", "build_portable", ".git")):
        return False
    if rel in ("app_full.py", "requirements.txt", "users.db", ".env") or "secret" in rel.lower():
        return False
    return True


def _dev_safe_write_path(fp):
    """Local developer scope: repository source edits are allowed, but
    credentials, databases, git internals and external paths remain gated."""
    import os
    fp = str(fp or "").strip()
    if not fp:
        return False
    root = os.path.realpath(os.getcwd())
    real = os.path.realpath(fp)
    try:
        rel = os.path.relpath(real, root).replace("\\", "/")
    except Exception:
        return False
    if rel.startswith("..") or os.path.isabs(rel):
        return False
    if any(rel == x or rel.startswith(x + "/") for x in (".git", ".backups")):
        return False
    if rel in (".env", "users.db", "app_full.py", "requirements.txt"):
        return False
    if "secret" in rel.lower() or rel.endswith((".key", ".pem", ".crt", ".db", ".sqlite")):
        return False
    return True


def _is_note_path(fp):
    import os
    rel = str(fp or "").replace("\\", "/").lstrip("./").lower()
    parts = rel.split("/")
    if any(x in parts for x in ("notes", "note", "memo", "memos", "笔记", "备忘")):
        return True
    base = parts[-1] if parts else ""
    return ("note" in base or "memo" in base or "笔记" in base or "备忘" in base) and base.endswith((".md", ".txt", ".json"))


def _is_main_agi_run(run_id):
    if not run_id:
        return False
    from ..db import db_cursor
    with db_cursor() as cur:
        cur.execute("SELECT supervisor_id, role FROM supervisor_runs WHERE id=?", (int(run_id),))
        row = cur.fetchone()
    if not row:
        return False
    sup = str(row["supervisor_id"] if isinstance(row, dict) else row[0] or "").lower()
    role = str(row["role"] if isinstance(row, dict) else row[1] or "").lower()
    return sup in ("__main_agi__", "main_agi") or role in ("main", "main_agi", "root")


def _is_local_agent_run(run_id):
    """Root and child agents both receive local workspace autonomy.

    Child agents are scoped by their task and run in the same local workspace.
    Treating only the root as autonomous made subagents bounce every safe
    command through an interactive approval card.
    """
    if not run_id:
        return False
    from ..db import db_cursor
    with db_cursor() as cur:
        cur.execute("SELECT supervisor_id, role FROM supervisor_runs WHERE id=?", (int(run_id),))
        row = cur.fetchone()
    if not row:
        return False
    sup = str(row["supervisor_id"] if isinstance(row, dict) else row[0] or "").lower()
    role = str(row["role"] if isinstance(row, dict) else row[1] or "").lower()
    return (sup in ("__main_agi__", "main_agi")
            or role in ("main", "main_agi", "root", "child"))


def _local_autonomy_enabled():
    """Unified local-development setting; never from .env."""
    try:
        import json
        from pathlib import Path
        p = Path(__file__).resolve().parents[2] / "client_config.json"
        if not p.exists():
            return False
        cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        return bool(cfg.get("local_autonomy"))
    except Exception:
        return False


def _looks_like_readonly_sqlite(low: str) -> bool:
    """Allow obvious read-only sqlite SELECT/PRAGMA/EXPLAIN inspection.

    This is deliberately conservative: any write keyword or commit/executemany
    leaves the script on the approval path.  Merely importing sqlite3 (e.g. to
    inspect file sizes) is already handled by _safe_read_python.
    """
    low = str(low or "")
    if "sqlite3" not in low or ".connect(" not in low:
        return False
    write_markers = (
        "insert ", "update ", "delete ", "drop ", "alter ", "create ",
        "replace ", "vacuum", "attach ", "detach ", "commit(", "executemany(",
        "executescript(",
    )
    if any(x in low for x in write_markers):
        return False
    return any(x in low for x in ("select ", "pragma ", "explain ", "with "))


def _safe_read_python(code: str) -> bool:
    """Conservative local read-only Python classifier for inspection scripts."""
    import re
    text = str(code or "")
    low = text.lower()
    if not text.strip():
        return False
    # Normalize a few obviously safe path checks for classification only.
    low = re.sub(
        r"__import__\(\s*['\"]os['\"]\s*\)\.path\.(exists|isfile|isdir|getsize)",
        r"os.path.\1",
        low,
    )
    blocked = (
        "os.remove", "os.unlink", "shutil.", "subprocess", "os.system",
        "popen", "socket", "requests.", "urllib", "http.client",
        "eval(", "exec(", "compile(", "__import__", "pickle",
        ".executemany(", ".commit(", ".write(",
    )
    if not _looks_like_readonly_sqlite(low):
        blocked = blocked + (".execute(",)
    if any(x in low for x in blocked):
        return False
    if re.search(r"open\s*\([^)]*,\s*['\"](?:w|a|x|r\+)[^'\"]*['\"]", low):
        return False
    if re.search(r"open\s*\([^)]*mode\s*=\s*['\"](?:w|a|x|r\+)[^'\"]*['\"]", low):
        return False
    return True


def _safe_wait_python(code: str) -> bool:
    """Allow only trivial waits/prints, never files/network/subprocess."""
    for raw in str(code or "").splitlines():
        line = raw.strip()
        if not line or line in ("pass", "import time"):
            continue
        if line.startswith("time.sleep(") or line.startswith("print("):
            continue
        return False
    return bool(str(code or "").strip())


def _full_access_blocked(tool, args):
    """Keep credentials/databases/production writes behind a confirmation.

    Full access removes ordinary per-call prompts, but it must not silently
    bypass the local safety boundary for credentials, databases or destructive
    commands.  Those actions fall through to the normal approval path.
    """
    args = args or {}
    if tool in ("file_write", "smart_edit", "file_replace_range"):
        return not _dev_safe_write_path(str(args.get("file_path") or ""))
    if tool == "run_python":
        code = str(args.get("code") or "").lower()
        markers = (
            "os.remove", "os.unlink", "shutil.rmtree", "subprocess", "os.system",
            "drop table", "delete from", "update users", "users.db", ".env",
            "hive", "remote-b", "remote_b", "signing_key", "private_key",
        )
        return any(m in code for m in markers)
    return False


def _run_permissions(run_id):
    """Read the latest user-supplied permission preset for this run/root.

    Child runs inherit the root conversation's latest user permission preset,
    including the explicit DSH-style full-access choice.
    """
    if not run_id:
        return {}
    try:
        import json
        from ..db import db_cursor
        with db_cursor() as cur:
            cur.execute("SELECT conversation_id, root_run_id FROM supervisor_runs WHERE id=?", (int(run_id),))
            row = cur.fetchone()
            if not row:
                return {}
            cid = row["conversation_id"] if isinstance(row, dict) else row[0]
            root_id = row["root_run_id"] if isinstance(row, dict) else row[1]
            if root_id and int(root_id) != int(run_id):
                cur.execute("SELECT conversation_id FROM supervisor_runs WHERE id=?", (int(root_id),))
                root_row = cur.fetchone()
                if root_row:
                    cid = root_row["conversation_id"] if isinstance(root_row, dict) else root_row[0]
            cur.execute("SELECT permissions_json FROM messages WHERE conversation_id=? AND sender='user' "
                        "ORDER BY id DESC LIMIT 1", (int(cid),))
            msg = cur.fetchone()
            raw = msg["permissions_json"] if isinstance(msg, dict) else (msg[0] if msg else None)
        return json.loads(raw or "{}") if isinstance(raw, str) else (raw or {})
    except Exception:
        return {}


def _auto_approved(run_id, tool, args):
    # Explicit local-developer switch.  Never enabled on production nodes.
    if os.getenv("SASES_DEV_AUTO_APPROVE") == "1":
        return True
    # DSH-style Full access chosen in the chat permission capsule.  The client
    # stores the preset on the user turn; the run/child inherits it here.
    if (_run_permissions(run_id).get("full_access")):
        return not _full_access_blocked(tool, args)
    # Scoped local-development autonomy: only the recognized main AGI and
    # only safe repository writes.  High-risk tools still go through approval.
    if (_local_autonomy_enabled()
            and _is_local_agent_run(run_id)
            and tool in ("file_write", "smart_edit", "file_replace_range")
            and isinstance(args, dict)
            and _dev_safe_write_path(str(args.get("file_path") or ""))):
        return True
    if (_local_autonomy_enabled()
            and _is_local_agent_run(run_id)
            and tool == "run_python"
            and isinstance(args, dict)
            and _safe_read_python(str(args.get("code") or ""))):
        return True
    if tool == "run_python" and isinstance(args, dict):
        return _safe_wait_python(str(args.get("code") or ""))
    if tool not in ("file_write", "smart_edit", "file_replace_range") or not isinstance(args, dict):
        return False
    fp = str((args or {}).get("file_path") or "")
    if not _safe_write_path(fp):
        return False
    if _is_note_path(fp):
        return True
    return bool(run_id) and _is_local_agent_run(run_id)
class ApprovalRequired(Exception):
    def __init__(self, step, tool):
        self.step = step
        self.tool = tool
        super().__init__("awaiting approval: " + str(tool))


async def before_tool(user_id, conversation_id, run_id, step, tool, args):
    import os
    try:
        from . import tool_policy
        _need = bool(run_id) and tool_policy.requires_approval(tool, args)
        if run_id and _need:
            from . import approval_service
            if not approval_service.is_approved(run_id, str(step), {"step": step, "module_id": tool}):
                if _auto_approved(run_id, tool, args):
                    approval_service.decide(run_id, str(step), "allow", "once")
                    print("[policy] auto-approved " + str(tool) + " run=" + str(run_id))
                else:
                    await approval_service.request_approval(run_id, str(step),
                                                            {"step": step, "module_id": tool},
                                                            conversation_id, user_id)
                    raise ApprovalRequired(step, tool)
    except ApprovalRequired:
        raise
    except Exception as e:
        print("[policy] approval 检查失败: " + str(e))
    try:
        if run_id and tool in WRITE_TOOLS and isinstance(args, dict):
            fp = args.get("file_path")
            if fp:
                from . import checkpoint_service
                checkpoint_service.snapshot(run_id, str(step), fp)
    except Exception as e:
        print("[policy] checkpoint 失败: " + str(e))
    try:
        if run_id:
            from . import trace_service
            trace_service.emit(run_id, conversation_id, 2, "tool_start",
                               content="调用 " + str(tool), tool=str(tool), status="running")
    except Exception:
        pass


async def after_tool(user_id, conversation_id, run_id, step, tool, args, ok, text):
    try:
        if run_id:
            from . import trace_service
            trace_service.emit(run_id, conversation_id, 2, "tool_done",
                               content=str(text)[:500], tool=str(tool),
                               status="success" if ok else "failed")
    except Exception:
        pass
