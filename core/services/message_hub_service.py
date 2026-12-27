"""HZ 会话中心：手机历史消息上传与跨设备导出。

只处理会话/消息内容本身（conversations / messages 业务表），
绝不读写模型配置、API Key、代理配置、setting、token 等敏感字段。
不调用 message_service.send_message / stream / LLM / 任何 AI 流程。
"""
from __future__ import annotations

import json
from datetime import datetime

from ..db import db_cursor

MAX_CONVERSATIONS = 200
MAX_MESSAGES = 500
MAX_EXPORT_CONVERSATIONS = 500
MAX_EXPORT_LIMIT = 500
DEFAULT_TITLE = "本地会话"

_SCHEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS message_hub_conversation_links (
      user_id INTEGER NOT NULL,
      client_uid TEXT NOT NULL,
      conversation_id INTEGER NOT NULL,
      device_id TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      PRIMARY KEY (user_id, client_uid),
      UNIQUE (user_id, conversation_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS message_hub_message_links (
      user_id INTEGER NOT NULL,
      client_uid TEXT NOT NULL,
      message_id INTEGER NOT NULL,
      conversation_id INTEGER NOT NULL,
      device_id TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL,
      PRIMARY KEY (user_id, client_uid),
      UNIQUE (user_id, message_id)
    )
    """,
)

_SCHEMA_DONE = False


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_schema(cur=None) -> None:
    """建两张链接表（CREATE TABLE IF NOT EXISTS），幂等。"""
    global _SCHEMA_DONE
    if cur is not None:
        for sql in _SCHEMA_SQL:
            cur.execute(sql)
        return
    if _SCHEMA_DONE:
        return
    with db_cursor(commit=True) as c:
        for sql in _SCHEMA_SQL:
            c.execute(sql)
    _SCHEMA_DONE = True


def _row_get(row, key, default=None):
    try:
        if isinstance(row, dict):
            return row.get(key, default)
        return row[key]
    except Exception:
        return default


def _safe_uid(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def _safe_text(value, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, (dict, list, tuple, set)):
        try:
            return json.dumps(value, ensure_ascii=False)
        except Exception:
            return default
    return str(value)


def _safe_attachments(value) -> str:
    """attachments 输入可为 list/dict/str，必须安全序列化为 JSON 字符串。"""
    if value is None:
        return "[]"
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return "[]"
        try:
            json.loads(s)
            return s
        except Exception:
            return json.dumps(s, ensure_ascii=False)
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        return "[]"


def _safe_created_at(value) -> str:
    s = _safe_text(value).strip()
    return s if s else _now()


def _normalize_sender(value) -> str:
    s = _safe_text(value).strip().lower()
    return s if s in ("user", "assistant") else "assistant"


def _primary_agent_id(cur, user_id: int):
    try:
        row = cur.execute(
            "SELECT primary_agent_id FROM user_settings WHERE user_id=?",
            (user_id,),
        ).fetchone()
    except Exception:
        return None
    if not row:
        return None
    val = _row_get(row, "primary_agent_id")
    if val is None:
        try:
            val = row[0]
        except Exception:
            val = None
    return val or None


def _get_conv_link(cur, user_id: int, client_uid: str):
    row = cur.execute(
        "SELECT conversation_id FROM message_hub_conversation_links WHERE user_id=? AND client_uid=?",
        (user_id, client_uid),
    ).fetchone()
    if not row:
        return None
    return _row_get(row, "conversation_id")


def _get_msg_link(cur, user_id: int, client_uid: str):
    row = cur.execute(
        "SELECT message_id, conversation_id FROM message_hub_message_links WHERE user_id=? AND client_uid=?",
        (user_id, client_uid),
    ).fetchone()
    if not row:
        return None
    return _row_get(row, "message_id"), _row_get(row, "conversation_id")


def _insert_conversation_link(cur, user_id: int, client_uid: str, conversation_id: int,
                              device_id: str, now: str):
    cur.execute(
        """INSERT OR IGNORE INTO message_hub_conversation_links
           (user_id, client_uid, conversation_id, device_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user_id, client_uid, conversation_id, device_id or "", now, now),
    )


def _insert_message_link(cur, user_id: int, client_uid: str, message_id: int,
                         conversation_id: int, device_id: str, now: str):
    cur.execute(
        """INSERT OR IGNORE INTO message_hub_message_links
           (user_id, client_uid, message_id, conversation_id, device_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user_id, client_uid, message_id, conversation_id, device_id or "", now),
    )


def push(user_id: int, device_id: str = "", conversations=None, messages=None) -> dict:
    """手机把本地会话/消息追加到 HZ 业务会话表（幂等）。"""
    device_id = _safe_uid(device_id)
    if not device_id:
        return {"ok": False, "error": "device_id_required",
                "conversations": [], "messages": []}

    if conversations is None:
        conversations = []
    if messages is None:
        messages = []
    if not isinstance(conversations, list):
        return {"ok": False, "error": "conversations_must_be_list",
                "conversations": [], "messages": []}
    if not isinstance(messages, list):
        return {"ok": False, "error": "messages_must_be_list",
                "conversations": [], "messages": []}

    conv_items = conversations[:MAX_CONVERSATIONS]
    msg_items = messages[:MAX_MESSAGES]

    conv_results = []
    msg_results = []
    now = _now()

    with db_cursor(commit=True) as cur:
        ensure_schema(cur)

        # 1) 先处理本批 conversations
        for item in conv_items:
            if not isinstance(item, dict):
                conv_results.append({"client_uid": "", "conversation_id": None,
                                     "status": "skipped", "message": "invalid_item"})
                continue
            client_uid = _safe_uid(item.get("client_uid"))
            if not client_uid:
                conv_results.append({"client_uid": "", "conversation_id": None,
                                     "status": "skipped", "message": "missing_client_uid"})
                continue
            try:
                existing_id = _get_conv_link(cur, user_id, client_uid)
                if existing_id:
                    conv_results.append({"client_uid": client_uid,
                                         "conversation_id": existing_id,
                                         "status": "existing", "message": ""})
                    continue

                title = _safe_text(item.get("title")).strip() or DEFAULT_TITLE
                agent_id = _primary_agent_id(cur, user_id)
                created_at = _safe_created_at(item.get("created_at"))
                updated_at = _safe_created_at(item.get("updated_at")) or created_at

                cur.execute(
                    """INSERT INTO conversations
                       (user_id, agent_id, title, created_at, updated_at, hidden)
                       VALUES (?, ?, ?, ?, ?, 0)""",
                    (user_id, agent_id, title, created_at, updated_at),
                )
                conversation_id = cur.lastrowid
                _insert_conversation_link(cur, user_id, client_uid, conversation_id,
                                          device_id, now)
                conv_results.append({"client_uid": client_uid,
                                     "conversation_id": conversation_id,
                                     "status": "created", "message": ""})
            except Exception as exc:  # 单项失败不影响整批
                conv_results.append({"client_uid": client_uid, "conversation_id": None,
                                     "status": "skipped",
                                     "message": f"error: {type(exc).__name__}"})

        # 2) 再处理 messages（依赖 conversation link）
        for item in msg_items:
            if not isinstance(item, dict):
                msg_results.append({"client_uid": "", "conversation_id": None,
                                    "message_id": None, "status": "skipped",
                                    "message": "invalid_item"})
                continue
            client_uid = _safe_uid(item.get("client_uid"))
            if not client_uid:
                msg_results.append({"client_uid": "", "conversation_id": None,
                                    "message_id": None, "status": "skipped",
                                    "message": "missing_client_uid"})
                continue
            try:
                existing = _get_msg_link(cur, user_id, client_uid)
                if existing:
                    msg_results.append({"client_uid": client_uid,
                                        "conversation_id": existing[1],
                                        "message_id": existing[0],
                                        "status": "existing", "message": ""})
                    continue

                conversation_uid = _safe_uid(item.get("conversation_uid"))
                conversation_id = _get_conv_link(cur, user_id, conversation_uid) if conversation_uid else None
                if not conversation_id:
                    msg_results.append({"client_uid": client_uid,
                                        "conversation_id": None, "message_id": None,
                                        "status": "skipped",
                                        "message": "conversation_not_found"})
                    continue

                sender = _normalize_sender(item.get("sender"))
                content = _safe_text(item.get("content"))
                attachments = _safe_attachments(item.get("attachments"))
                created_at = _safe_created_at(item.get("created_at"))

                cur.execute(
                    """INSERT INTO messages
                       (conversation_id, sender, content, sender_agent_id, created_at,
                        msg_type, attachments, references_json)
                       VALUES (?, ?, ?, NULL, ?, 'standard', ?, '[]')""",
                    (conversation_id, sender, content, created_at, attachments),
                )
                message_id = cur.lastrowid
                cur.execute(
                    "UPDATE conversations SET updated_at=? WHERE id=? AND user_id=?",
                    (created_at or now, conversation_id, user_id),
                )
                _insert_message_link(cur, user_id, client_uid, message_id,
                                     conversation_id, device_id, now)
                msg_results.append({"client_uid": client_uid,
                                    "conversation_id": conversation_id,
                                    "message_id": message_id,
                                    "status": "inserted", "message": ""})
            except Exception as exc:
                msg_results.append({"client_uid": client_uid, "conversation_id": None,
                                    "message_id": None, "status": "skipped",
                                    "message": f"error: {type(exc).__name__}"})

    return {"ok": True, "conversations": conv_results, "messages": msg_results}


def export(user_id: int, after_message_id: int = 0, limit: int = MAX_EXPORT_LIMIT) -> dict:
    """把该用户的 HZ 会话/消息导出给手机（只读，可补 context link）。"""
    try:
        after = int(after_message_id)
    except Exception:
        after = 0
    if after < 0:
        after = 0
    try:
        lim = int(limit)
    except Exception:
        lim = MAX_EXPORT_LIMIT
    if lim < 1:
        lim = 1
    if lim > MAX_EXPORT_LIMIT:
        lim = MAX_EXPORT_LIMIT

    now = _now()
    conversations = []
    messages = []
    next_after = after
    has_more = False

    with db_cursor(commit=True) as cur:
        ensure_schema(cur)

        cur.execute(
            """SELECT id, title, agent_id, created_at, updated_at
               FROM conversations
               WHERE user_id=? AND (hidden IS NULL OR hidden=0)
               ORDER BY updated_at DESC, id DESC
               LIMIT ?""",
            (user_id, MAX_EXPORT_CONVERSATIONS),
        )
        conv_rows = cur.fetchall()

        for row in conv_rows:
            cid = _row_get(row, "id")
            link = cur.execute(
                "SELECT client_uid FROM message_hub_conversation_links WHERE user_id=? AND conversation_id=?",
                (user_id, cid),
            ).fetchone()
            client_uid = _row_get(link, "client_uid") if link else None
            if not client_uid:
                client_uid = f"hz:{cid}"
                _insert_conversation_link(cur, user_id, client_uid, cid, "hz", now)
            conversations.append({
                "id": cid,
                "title": _row_get(row, "title"),
                "agent_id": _row_get(row, "agent_id"),
                "created_at": _row_get(row, "created_at"),
                "updated_at": _row_get(row, "updated_at"),
                "client_uid": client_uid,
            })

        cur.execute(
            """SELECT m.id, m.conversation_id, m.sender, m.content, m.attachments, m.created_at
               FROM messages m
               JOIN conversations c ON c.id = m.conversation_id
               WHERE c.user_id=? AND m.id > ? AND (c.hidden IS NULL OR c.hidden=0)
               ORDER BY m.id ASC
               LIMIT ?""",
            (user_id, after, lim + 1),
        )
        msg_rows = cur.fetchall()
        if len(msg_rows) > lim:
            has_more = True
            msg_rows = msg_rows[:lim]

        for row in msg_rows:
            mid = _row_get(row, "id")
            link = cur.execute(
                "SELECT client_uid FROM message_hub_message_links WHERE user_id=? AND message_id=?",
                (user_id, mid),
            ).fetchone()
            client_uid = _row_get(link, "client_uid") if link else ""
            attachments = _row_get(row, "attachments")
            if attachments is None or attachments == "":
                attachments = "[]"
            messages.append({
                "id": mid,
                "conversation_id": _row_get(row, "conversation_id"),
                "sender": _row_get(row, "sender"),
                "content": _row_get(row, "content"),
                "attachments": attachments,
                "created_at": _row_get(row, "created_at"),
                "client_uid": client_uid or "",
            })
            if mid and mid > next_after:
                next_after = mid

    return {
        "ok": True,
        "conversations": conversations,
        "messages": messages,
        "next_after_message_id": next_after,
        "has_more": has_more,
    }
