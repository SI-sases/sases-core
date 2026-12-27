import asyncio
import sqlite3

import core.db as db
from core.services.message import send as message_send


def test_wait_for_conversation_idle_waits_for_active_root(tmp_path, monkeypatch):
    path = str(tmp_path / "turn.db")
    monkeypatch.setattr(db, "DB_PATH", path)
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE supervisor_runs(id INTEGER PRIMARY KEY, conversation_id INTEGER, "
        "role TEXT, status TEXT);"
        "INSERT INTO supervisor_runs(id,conversation_id,role,status) VALUES(1,7,'root','running');"
    )
    con.commit()
    con.close()

    async def scenario():
        task = asyncio.create_task(message_send._wait_for_conversation_idle(7, timeout=5))
        await asyncio.sleep(0.2)
        assert not task.done()
        con = sqlite3.connect(path)
        con.execute("UPDATE supervisor_runs SET status='completed' WHERE id=1")
        con.commit()
        con.close()
        assert await asyncio.wait_for(task, timeout=2) is True

    asyncio.run(scenario())


def test_conversation_lock_is_identity_stable():
    assert message_send._conversation_root_lock(7) is message_send._conversation_root_lock(7)
