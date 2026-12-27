import sqlite3

import core.db as db
from core.services import device_command_service


def test_cancelled_command_keeps_cancelled_status(tmp_path, monkeypatch):
    path = str(tmp_path / "device_commands.db")
    monkeypatch.setattr(db, "DB_PATH", path)
    item = device_command_service.add_command(9, "node-x", '{"action":"remote_model.chat"}')
    command_id = item["id"]
    assert device_command_service.cancel(9, command_id) is True
    assert device_command_service.finish(9, command_id, "completed", "late result") is False
    con = sqlite3.connect(path)
    row = con.execute("SELECT status,result FROM device_commands WHERE id=?", (command_id,)).fetchone()
    con.close()
    assert row[0] == "cancelled"


def test_scrub_removes_prompt_and_result_payload(tmp_path, monkeypatch):
    path = str(tmp_path / "device_scrub.db")
    monkeypatch.setattr(db, "DB_PATH", path)
    item = device_command_service.add_command(9, "node-x", '{"action":"remote_model.chat","prompt":"secret"}')
    command_id = item["id"]
    device_command_service.finish(9, command_id, "completed", "secret answer")
    assert device_command_service.scrub_command(9, command_id) is True
    con = sqlite3.connect(path)
    content, result = con.execute(
        "SELECT content,result FROM device_commands WHERE id=?", (command_id,)
    ).fetchone()
    assert "secret" not in content
    assert result == "[redacted]"
    details = [r[0] for r in con.execute(
        "SELECT detail FROM device_command_events WHERE command_id=?", (command_id,)
    ).fetchall()]
    con.close()
    assert all("secret" not in str(x) for x in details)


def test_stale_remote_command_is_recovered(tmp_path, monkeypatch):
    path = str(tmp_path / "device_recovery.db")
    monkeypatch.setattr(db, "DB_PATH", path)
    from core.services import remote_command_recovery
    item = device_command_service.add_command(9, "node-x", '{"action":"remote_model.chat","prompt":"stale"}')
    con = sqlite3.connect(path)
    con.execute("UPDATE device_commands SET created_at='2000-01-01T00:00:00' WHERE id=?", (item["id"],))
    con.commit()
    con.close()
    assert remote_command_recovery.recover_once(60) == 1
    con = sqlite3.connect(path)
    status, content = con.execute("SELECT status,content FROM device_commands WHERE id=?", (item["id"],)).fetchone()
    con.close()
    assert status == "cancelled"
    assert "stale" not in content
