"""HZ message hub: phone history push and HZ-to-phone export."""
import pytest

import core.db as db
from core.services import message_hub_service as hub
from core.services import message_service


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "message_hub.db"))
    monkeypatch.setattr(db, "_INIT_DONE", False)
    monkeypatch.setattr(hub, "_SCHEMA_DONE", False)
    db.init_db()
    with db.db_cursor(commit=True) as cur:
        for uid in (9001, 9002, 9003, 9004, 9005, 9999):
            cur.execute(
                "INSERT INTO users(id,username,password_hash,sases_id) VALUES(?,?,?,?)",
                (uid, "u%d" % uid, "x", "sases_%d" % uid),
            )
    yield hub
    monkeypatch.setattr(hub, "_SCHEMA_DONE", False)


def _csv(cid="c1", title="Phone conversation"):
    return {"client_uid": cid, "title": title,
            "created_at": "2026-12-26 10:00:00", "updated_at": "2026-12-26 10:00:00"}


def _msg(mid, cid, sender, content):
    return {"client_uid": mid, "conversation_uid": cid, "sender": sender,
            "content": content, "attachments": [],
            "created_at": "2026-12-26 10:00:01"}


def test_push_projects_into_hz_business_tables_and_is_idempotent(env):
    first = env.push(9001, "phone-1", [_csv()], [
        _msg("m1", "c1", "user", "hello"),
        _msg("m2", "c1", "assistant", "hi"),
    ])
    assert first["ok"] is True
    assert first["conversations"][0]["status"] == "created"
    conv_id = first["conversations"][0]["conversation_id"]
    assert first["conversations"][0]["conversation_id"] == conv_id
    assert [m["status"] for m in first["messages"]] == ["inserted", "inserted"]

    convs = message_service.list_conversations(9001)
    assert convs and convs[0]["id"] == conv_id
    assert convs[0]["title"] == "Phone conversation"
    msgs = message_service.get_messages(9001, conv_id, 50, 0)
    assert [(m["sender"], m["content"]) for m in msgs] == [
        ("user", "hello"), ("assistant", "hi")]

    again = env.push(9001, "phone-2", [_csv()], [
        _msg("m1", "c1", "user", "hello"),
        _msg("m2", "c1", "assistant", "hi"),
    ])
    assert again["conversations"][0]["status"] == "existing"
    assert again["conversations"][0]["conversation_id"] == conv_id
    assert [m["status"] for m in again["messages"]] == ["existing", "existing"]
    assert len(message_service.list_conversations(9001)) == 1


def test_push_appends_and_rejects_unknown_conversation(env):
    first = env.push(9002, "phone-1", [_csv("c2")], [_msg("m1", "c2", "user", "one")])
    assert first["conversations"][0]["status"] == "created"

    second = env.push(9002, "phone-1", [], [
        _msg("m2", "c2", "assistant", "two"),
        _msg("m3", "missing", "user", "orphan"),
    ])
    assert second["messages"][0]["status"] == "inserted"
    assert second["messages"][1]["status"] == "skipped"
    conv_id = first["conversations"][0]["conversation_id"]
    contents = [m["content"] for m in message_service.get_messages(9002, conv_id, 50, 0)]
    assert contents == ["one", "two"]


def test_export_native_conversation_gets_stable_client_uid(env):
    native_id = message_service.create_conversation(9003, None, "HZ native")
    with db.db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO messages(conversation_id,sender,content,msg_type,attachments) "
            "VALUES(?,?,?,?,?)",
            (native_id, "user", "native message", "standard", "[]"),
        )
    first = env.export(9003, 0, 500)
    assert first["conversations"][0]["id"] == native_id
    assert first["conversations"][0]["client_uid"] == "hz:%s" % native_id
    assert any(m["content"] == "native message" for m in first["messages"])
    with db.db_cursor() as cur:
        links = cur.execute(
            "SELECT COUNT(*) AS n FROM message_hub_conversation_links "
            "WHERE user_id=? AND conversation_id=?", (9003, native_id),
        ).fetchone()
    assert links["n"] == 1

    second = env.export(9003, 0, 500)
    assert second["conversations"][0]["client_uid"] == "hz:%s" % native_id
    with db.db_cursor() as cur:
        links2 = cur.execute(
            "SELECT COUNT(*) AS n FROM message_hub_conversation_links "
            "WHERE user_id=? AND conversation_id=?", (9003, native_id),
        ).fetchone()
    assert links2["n"] == 1


def test_export_is_user_scoped_and_returns_phone_messages(env):
    pushed = env.push(9004, "phone-1", [_csv("c4")], [_msg("m4", "c4", "user", "mine")])
    pushed_conv = pushed["conversations"][0]["conversation_id"]
    exported = env.export(9004, 0, 500)
    assert [c["id"] for c in exported["conversations"]] == [pushed_conv]
    assert exported["messages"][0]["content"] == "mine"
    assert exported["messages"][0]["client_uid"] == "m4"

    other = env.export(9999, 0, 500)
    assert other["conversations"] == []
    assert other["messages"] == []


def test_export_after_cursor_pages_messages(env):
    conv = message_service.create_conversation(9005, None, "paging")
    with db.db_cursor(commit=True) as cur:
        for i in range(3):
            cur.execute(
                "INSERT INTO messages(conversation_id,sender,content,msg_type,attachments) "
                "VALUES(?,?,?,?,?)", (conv, "user", "m%d" % i, "standard", "[]"),
            )
    first = env.export(9005, 0, 1)
    assert len(first["messages"]) == 1
    assert first["has_more"] is True
    cursor = first["next_after_message_id"]
    second = env.export(9005, cursor, 500)
    assert [m["content"] for m in second["messages"]] == ["m1", "m2"]
    assert second["next_after_message_id"] > cursor
