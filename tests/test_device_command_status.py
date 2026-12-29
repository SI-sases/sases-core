from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.services import device_command_service as svc


class FakeCursor:
    rowcount = 1
    def __init__(self):
        self.params = None
    def execute(self, sql, params):
        self.params = params
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


def _finish(monkeypatch, status):
    cur = FakeCursor()
    monkeypatch.setattr(svc, "ensure_schema", lambda: None)
    monkeypatch.setattr(svc, "db_cursor", lambda commit=True: cur)
    monkeypatch.setattr(svc, "_event", lambda *args, **kwargs: None)
    svc.finish(1, 99, status, "result")
    return cur.params[0]


def test_success_aliases_become_completed(monkeypatch):
    for status in ("done", "ok", "success", "completed"):
        assert _finish(monkeypatch, status) == "completed"


def test_failure_status_is_preserved(monkeypatch):
    assert _finish(monkeypatch, "error") == "error"
    assert _finish(monkeypatch, "failed") == "failed"
