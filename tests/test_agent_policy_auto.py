from core.services.agent_policy import _auto_approved, _is_note_path, _safe_read_python
from core.services import agent_policy


def test_note_paths_auto_approved():
    assert _is_note_path("data/notes/e2e-note.md")
    assert _is_note_path("notes/today.md")
    assert _is_note_path("data/memo/2026-12-07.txt")
    assert _is_note_path("笔记/今日.md")
    assert _auto_approved(None, "file_write", {"file_path": "data/notes/a.md"}) is True


def test_normal_paths_not_auto_approved():
    assert not _is_note_path("core/services/agent_policy.py")
    assert not _is_note_path("data/e2e-timeout.txt")
    assert _auto_approved(None, "file_write", {"file_path": "core/x.py"}) is False
    assert _auto_approved(None, "delete_block", {"file_path": "data/notes/a.md"}) is False
    assert _auto_approved(None, "file_write", {"file_path": "core/notes/a.md"}) is False
    assert _auto_approved(None, "file_write", {"file_path": ".env"}) is False


def test_readonly_db_metadata_python_is_safe():
    code = (
        "import sqlite3, glob, os\n"
        "for db in glob.glob('data/*.db'):\n"
        "    print(db, os.path.getsize(db))\n"
    )
    assert _safe_read_python(code) is True


def test_write_python_still_gated():
    assert _safe_read_python("open('x', 'w').write('x')") is False
    assert _safe_read_python("os.remove('x')") is False
    assert _safe_read_python(
        "import sqlite3\n"
        "con=sqlite3.connect('users.db')\n"
        "con.execute('SELECT count(*) FROM users')\n"
    ) is True
    assert _safe_read_python(
        "import sqlite3\n"
        "con=sqlite3.connect('users.db')\n"
        "con.execute('DELETE FROM users')\n"
    ) is False


def test_full_access_permission_auto_approves(monkeypatch):
    monkeypatch.setattr(agent_policy, "_run_permissions", lambda run_id: {"full_access": True})
    assert agent_policy._auto_approved(1, "mcp.1.tool", {}) is True
    assert agent_policy._auto_approved(1, "api_call", {"url": "https://example.invalid"}) is True


def test_full_access_keeps_sensitive_gates(monkeypatch):
    monkeypatch.setattr(agent_policy, "_run_permissions", lambda run_id: {"full_access": True})
    assert agent_policy._auto_approved(1, "file_write", {"file_path": ".env"}) is False
    assert agent_policy._auto_approved(1, "run_python", {"code": "import os; os.remove('x')"}) is False
