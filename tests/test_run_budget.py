from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.services import run_service


class FakeCursor:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params):
        self.calls.append((sql, params))

    def __enter__(self):
        return self


class FakeDbCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        return self.cursor

    def __exit__(self, exc_type, exc, tb):
        return False


def _run(monkeypatch, budget):
    cursor = FakeCursor()
    monkeypatch.setattr(run_service, "db_cursor", lambda commit=True: FakeDbCursor(cursor))
    monkeypatch.setattr(
        "core.services.supervisor_service.create_run",
        lambda *args, **kwargs: 777,
    )
    run_service.create_run(
        1, 2, "chat", "budget test", budget_tokens=budget
    )
    return cursor


def test_default_budget_is_persisted_on_run(monkeypatch):
    cursor = _run(monkeypatch, 0)
    updates = [call for call in cursor.calls if "budget_tokens" in call[0]]
    assert updates, cursor.calls
    assert updates[0][1] == (800000, 777)


def test_explicit_budget_is_persisted_unchanged(monkeypatch):
    cursor = _run(monkeypatch, 1234)
    updates = [call for call in cursor.calls if "budget_tokens" in call[0]]
    assert updates, cursor.calls
    assert updates[0][1] == (1234, 777)
