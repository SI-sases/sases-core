import sqlite3

import core.db as db
from core.services import chat_event_service, agent_compact


def _setup(path):
    c = sqlite3.connect(path)
    c.executescript("""
    CREATE TABLE chat_events(
      id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER, turn_id INTEGER,
      seq INTEGER, type TEXT, payload_json TEXT, source_key TEXT, created_at TEXT);
    CREATE UNIQUE INDEX idx_chat_events_seq ON chat_events(conversation_id, seq);
    """)
    c.commit()
    c.close()


def test_append_event_once_deduplicates(tmp_path, monkeypatch):
    path = str(tmp_path / "events.db")
    _setup(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    first = chat_event_service.append_event_once(
        1, None, "context_injection", {"source": "skills", "chars": 5},
        source_key="ctx:9:skills")
    assert first
    second = chat_event_service.append_event_once(
        1, None, "context_injection", {"source": "skills", "chars": 5},
        source_key="ctx:9:skills")
    assert second is None
    events = chat_event_service.list_events(1)
    assert len(events) == 1
    assert events[0]["type"] == "context_injection"
    assert events[0]["payload"]["source"] == "skills"


def test_compaction_helper_uses_durable_event_api(monkeypatch):
    calls = []
    original = chat_event_service.append_event_once

    def fake(conversation_id, turn_id, event_type, payload=None, source_key=None):
        calls.append((conversation_id, event_type, payload, source_key))
        return {"seq": 1}

    monkeypatch.setattr(chat_event_service, "append_event_once", fake)
    try:
        agent_compact._compact_event(
            3, "compaction_completed", {"phase": "completed", "count": 4},
            "compact:3:10:completed")
    finally:
        monkeypatch.setattr(chat_event_service, "append_event_once", original)
    assert calls == [(3, "compaction_completed", {"phase": "completed", "count": 4},
                      "compact:3:10:completed")]
