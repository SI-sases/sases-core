"""Cross-device command channel: register devices, queue commands, return results."""
from __future__ import annotations
import hashlib
import json
import secrets
from datetime import datetime
from ..db import db_cursor


def _redact_command_content(content):
    """Redact P1 input values before storing audit-visible command content."""
    try:
        obj = json.loads(str(content or ""))
        if isinstance(obj, dict) and obj.get("action") == "mobile.input_text":
            args = obj.get("args")
            if isinstance(args, dict) and "value" in args:
                args["value"] = "***"
                return json.dumps(obj, ensure_ascii=False)
    except Exception:
        pass
    return content


def ensure_schema():
    with db_cursor(commit=True) as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS user_devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            device_id TEXT NOT NULL,
            name TEXT,
            device_type TEXT DEFAULT 'desktop',
            online INTEGER DEFAULT 1,
            last_seen TEXT,
            UNIQUE(user_id, device_id))""")
        cur.execute("""CREATE TABLE IF NOT EXISTS controller_devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            controller_id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            token_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            revoked_at TEXT NOT NULL DEFAULT '')""")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_controller_devices_user ON controller_devices(user_id,status)")
        cur.execute("""CREATE TABLE IF NOT EXISTS device_commands (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            source_device TEXT,
            target_device TEXT NOT NULL,
            content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            result TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL)""")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_device_cmd_target ON device_commands(user_id,target_device,status)")
        cur.execute("""CREATE TABLE IF NOT EXISTS device_command_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            command_id INTEGER,
            user_id INTEGER,
            event TEXT,
            detail TEXT,
            created_at TEXT NOT NULL)""")
    _ensure_columns()


def _event(cur, user_id, command_id, event, detail=""):
    try:
        cur.execute("INSERT INTO device_command_events(command_id,user_id,event,detail,created_at) VALUES(?,?,?,?,?)",
                    (int(command_id or 0), int(user_id or 0), str(event), str(detail or "")[:500], datetime.now().isoformat()))
    except Exception:
        pass


def _ensure_columns():
    with db_cursor(commit=True) as cur:
        cols = {r[1] for r in cur.execute("PRAGMA table_info(device_commands)").fetchall()}
        for name in ("claimed_at", "finished_at", "progress", "controller_id"):
            if name not in cols:
                try:
                    cur.execute(f"ALTER TABLE device_commands ADD COLUMN {name} TEXT")
                except Exception:
                    pass
    return


def register(user_id: int, device_id: str, name: str = "", device_type: str = "desktop") -> dict:
    ensure_schema()
    now = datetime.now().isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute("""INSERT INTO user_devices(user_id,device_id,name,device_type,online,last_seen)
                       VALUES(?,?,?,?,1,?)
                       ON CONFLICT(user_id,device_id) DO UPDATE SET name=excluded.name,
                       device_type=excluded.device_type,online=1,last_seen=excluded.last_seen""",
                    (int(user_id), str(device_id), name or device_id, device_type, now))
    return {"device_id": device_id, "name": name or device_id, "device_type": device_type, "online": True}


def heartbeat(user_id: int, device_id: str) -> dict:
    ensure_schema()
    now = datetime.now().isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE user_devices SET last_seen=?,online=1 WHERE user_id=? AND device_id=?",
                    (now, int(user_id), str(device_id)))
    return {"ok": True, "device_id": device_id, "last_seen": now}


def list_devices(user_id: int) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT device_id,name,device_type,online,last_seen FROM user_devices WHERE user_id=? ORDER BY last_seen DESC", (int(user_id),))
        rows = [dict(r) for r in cur.fetchall()]
    now = datetime.now()
    for r in rows:
        try:
            r["online"] = (now - datetime.fromisoformat(str(r.get("last_seen") or ""))).total_seconds() < 180
        except Exception:
            r["online"] = False
    return rows


def delete_device(user_id: int, device_id: str) -> bool:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM user_devices WHERE user_id=? AND device_id=?",
                    (int(user_id), str(device_id)))
        return cur.rowcount > 0


def register_controller(user_id: int, name: str = "SASES Web Controller") -> dict:
    ensure_schema()
    now = datetime.now().isoformat()
    controller_id = "ctl_" + secrets.token_hex(8)
    token = "sases_ctl_" + secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO controller_devices(user_id,controller_id,name,token_hash,status,created_at) "
                    "VALUES(?,?,?,?,'active',?)",
                    (int(user_id), controller_id, name or controller_id, token_hash, now))
    return {"controller_id": controller_id, "name": name or controller_id, "token": token, "created_at": now}


def list_controllers(user_id: int) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT controller_id,name,status,created_at,revoked_at FROM controller_devices "
            "WHERE user_id=? ORDER BY created_at DESC LIMIT 100",
            (int(user_id),),
        ).fetchall()
        return [dict(r) for r in rows]


def revoke_controller(user_id: int, controller_id: str) -> bool:
    ensure_schema()
    now = datetime.now().isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE controller_devices SET status='revoked',revoked_at=? "
            "WHERE user_id=? AND controller_id=? AND status='active'",
            (now, int(user_id), str(controller_id)),
        )
        return cur.rowcount > 0


def verify_controller(user_id: int, token: str | None) -> dict | None:
    if not token:
        return None
    ensure_schema()
    token_hash = hashlib.sha256(str(token).encode("utf-8")).hexdigest()
    with db_cursor() as cur:
        row = cur.execute(
            "SELECT controller_id,name,token_hash,status FROM controller_devices "
            "WHERE user_id=? AND token_hash=? AND status='active' LIMIT 1",
            (int(user_id), token_hash),
        ).fetchone()
    if not row or not secrets.compare_digest(str(row["token_hash"]), token_hash):
        return None
    return {"controller_id": str(row["controller_id"]), "name": str(row["name"] or "")}


def add_command(user_id: int, target_device: str, content: str, source_device: str = "", controller_id: str = "") -> dict:
    ensure_schema()
    now = datetime.now().isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO device_commands(user_id,source_device,target_device,content,status,created_at,updated_at,controller_id) "
                    "VALUES(?,?,?,?,'pending',?,?,?)",
                    (int(user_id), source_device, target_device, content, now, now, controller_id))
        cid = cur.lastrowid
        _event(cur, user_id, cid, "queued", _redact_command_content(content))
    return {"id": cid, "target_device": target_device, "content": content, "status": "pending", "created_at": now,
            "source_device": source_device, "controller_id": controller_id}


def list_commands(user_id: int, target_device: str = "", status: str = "") -> list[dict]:
    ensure_schema()
    sql = "SELECT id,source_device,target_device,content,status,result,progress,created_at,updated_at,controller_id FROM device_commands WHERE user_id=?"
    args = [int(user_id)]
    if target_device:
        sql += " AND target_device=?"; args.append(target_device)
    if status:
        sql += " AND status=?"; args.append(status)
    sql += " ORDER BY id ASC LIMIT 100"
    with db_cursor() as cur:
        cur.execute(sql, args)
        return [dict(r) for r in cur.fetchall()]


def get_command(user_id: int, command_id: int) -> dict | None:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT id,source_device,target_device,content,status,result,progress,created_at,updated_at,controller_id "
                    "FROM device_commands WHERE id=? AND user_id=?", (int(command_id), int(user_id)))
        row = cur.fetchone()
        return dict(row) if row else None


def claim(user_id: int, command_id: int, device_id: str) -> bool:
    ensure_schema()
    now = datetime.now().isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE device_commands SET status='running',updated_at=?,claimed_at=? "
                    "WHERE id=? AND user_id=? AND target_device=? AND status='pending'",
                    (now, now, int(command_id), int(user_id), device_id))
        if cur.rowcount:
            row = cur.execute("SELECT content FROM device_commands WHERE id=? AND user_id=?",
                              (int(command_id), int(user_id))).fetchone()
            if row is not None:
                redacted = _redact_command_content(row[0])
                cur.execute("UPDATE device_commands SET content=? WHERE id=? AND user_id=?",
                            (redacted, int(command_id), int(user_id)))
            _event(cur, user_id, command_id, "claimed", device_id)
        return cur.rowcount > 0


def finish(user_id: int, command_id: int, status: str, result: str) -> bool:
    ensure_schema()
    now = datetime.now().isoformat()
    normalized = str(status or "done").strip().lower()
    if normalized in ("done", "ok", "success"):
        normalized = "completed"
    with db_cursor(commit=True) as cur:
        # A cancelled command must never be revived by a late result from a
        # remote worker. The device can ignore the late result and free itself.
        cur.execute("UPDATE device_commands SET status=?,result=?,updated_at=?,finished_at=? "
                    "WHERE id=? AND user_id=? AND status!='cancelled'",
                    (normalized, result[:4000000], now, now, int(command_id), int(user_id)))
        if cur.rowcount:
            _event(cur, user_id, command_id, "result", str(normalized))
        return cur.rowcount > 0


def cancel(user_id: int, command_id: int) -> bool:
    ensure_schema()
    now = datetime.now().isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE device_commands SET status='cancelled',updated_at=?,finished_at=? "
                    "WHERE id=? AND user_id=? AND status IN ('pending','running')",
                    (now, now, int(command_id), int(user_id)))
        if cur.rowcount:
            _event(cur, user_id, command_id, "cancelled", "")
        return cur.rowcount > 0


def scrub_command(user_id: int, command_id: int) -> bool:
    """Remove remote-model prompt/tool/result payload from durable command audit."""
    ensure_schema()
    now = datetime.now().isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE device_commands SET content=?,result=?,updated_at=? WHERE id=? AND user_id=?",
                    ('{"action":"remote_model.chat","redacted":true}', "[redacted]", now,
                     int(command_id), int(user_id)))
        cur.execute("UPDATE device_command_events SET detail='[redacted]' WHERE command_id=? AND user_id=?",
                    (int(command_id), int(user_id)))
        _event(cur, user_id, int(command_id), "scrubbed", "remote model payload redacted")
        return cur.rowcount >= 0


def set_progress(user_id: int, command_id: int, text: str) -> bool:
    ensure_schema()
    now = datetime.now().isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE device_commands SET progress=?,updated_at=? WHERE id=? AND user_id=? AND status IN ('pending','running')",
                    (str(text or "")[:500], now, int(command_id), int(user_id)))
        return cur.rowcount > 0


def list_events(user_id: int, command_id: int) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT id,command_id,event,detail,created_at FROM device_command_events WHERE user_id=? AND command_id=? ORDER BY id ASC",
                    (int(user_id), int(command_id)))
        return [dict(r) for r in cur.fetchall()]
