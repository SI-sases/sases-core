import sqlite3
from pathlib import Path

from agi import test_tools


def test_test_run_rejects_files_outside_tests(tmp_path, monkeypatch):
    monkeypatch.setenv("SASES_FS_ROOT", str(tmp_path))
    (tmp_path / "x.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    result = test_tools.run({"tests": ["x.py"]})
    assert not result["ok"]
    assert "tests/*.py" in result["error"]


def test_test_run_rejects_missing_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SASES_FS_ROOT", str(tmp_path))
    result = test_tools.run({"tests": ["tests/missing.py"]})
    assert not result["ok"]
    assert "not found" in result["error"]
