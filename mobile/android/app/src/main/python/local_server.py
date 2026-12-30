import asyncio
import hashlib
import io
import json
import mimetypes
import os
import platform
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote

_server = None
_WWW = None
_DB = None
_CORE = None
_ARTIFACTS = None
_HZ_DEFAULT_URL = (os.environ.get("SASES_HUB_URL") or "").rstrip("/")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _local_upload(body, image=False):
    import base64 as _b64
    raw = str(body.get("base64_data") or "")
    if "," in raw:
        raw = raw.split(",", 1)[1]
    if not raw:
        raise ValueError("base64_data required")
    data = _b64.b64decode(raw)
    if len(data) > 30 * 1024 * 1024:
        raise ValueError("attachment too large")
    original = str(body.get("original_name") or body.get("name") or "file")
    ext = Path(original).suffix.lower()
    if image and ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"):
        ext = ".png"
    if not ext:
        ext = ".bin"
    root = Path(os.environ.get("SASES_UPLOAD_DIR") or (Path(_DB).parent / "uploads" if _DB else "uploads"))
    root.mkdir(parents=True, exist_ok=True)
    name = "local_" + secrets.token_hex(8) + ext
    (root / name).write_bytes(data)
    mime = mimetypes.guess_type(name)[0] or ("image/png" if image else "application/octet-stream")
    return {"success": True, "url": "/uploads/" + name, "file_id": name,
            "original_name": original, "mime_type": mime, "size": len(data)}


def _connect():
    conn = sqlite3.connect(_DB, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _auth_user_id(handler):
    authz = handler.headers.get("Authorization") or ""
    token = authz[7:].strip() if authz.lower().startswith("bearer ") else ""
    if not token or _CORE is None:
        return None
    data = _CORE.auth_from_token(token)
    if not isinstance(data, dict):
        return None
    try:
        return int(data.get("user_id"))
    except (TypeError, ValueError):
        return None


def _ensure_device_schema(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS local_user_devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            device_id TEXT NOT NULL,
            name TEXT,
            device_type TEXT DEFAULT 'desktop',
            online INTEGER DEFAULT 1,
            last_seen TEXT,
            last_seen_epoch REAL DEFAULT 0,
            UNIQUE(user_id, device_id)
        );
        CREATE TABLE IF NOT EXISTS local_controller_devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            controller_id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            token_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            revoked_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS local_device_commands (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            source_device TEXT,
            target_device TEXT NOT NULL,
            content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            result TEXT,
            progress TEXT,
            controller_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            claimed_at TEXT,
            finished_at TEXT
        );
        """
    )
    conn.commit()


def _device_conn():
    conn = _connect()
    _ensure_device_schema(conn)
    return conn


def _device_register(user_id, device_id, name="", device_type="desktop"):
    if not device_id:
        return {"error": "device_id required"}
    now = _now()
    epoch = time.time()
    conn = _device_conn()
    try:
        conn.execute(
            "INSERT INTO local_user_devices(user_id,device_id,name,device_type,online,last_seen,last_seen_epoch) "
            "VALUES(?,?,?,?,1,?,?) ON CONFLICT(user_id,device_id) DO UPDATE SET "
            "name=excluded.name,device_type=excluded.device_type,online=1,"
            "last_seen=excluded.last_seen,last_seen_epoch=excluded.last_seen_epoch",
            (int(user_id), str(device_id), name or device_id, device_type or "desktop", now, epoch),
        )
        conn.commit()
    finally:
        conn.close()
    return {"device_id": device_id, "name": name or device_id,
            "device_type": device_type or "desktop", "online": True}


def _device_heartbeat(user_id, device_id):
    now = _now()
    epoch = time.time()
    conn = _device_conn()
    try:
        cur = conn.execute(
            "UPDATE local_user_devices SET last_seen=?,last_seen_epoch=?,online=1 "
            "WHERE user_id=? AND device_id=?",
            (now, epoch, int(user_id), str(device_id)),
        )
        conn.commit()
        if cur.rowcount == 0:
            return _device_register(user_id, device_id)
    finally:
        conn.close()
    return {"ok": True, "device_id": device_id, "last_seen": now}


def _device_list(user_id):
    conn = _device_conn()
    try:
        rows = conn.execute(
            "SELECT device_id,name,device_type,online,last_seen,last_seen_epoch "
            "FROM local_user_devices WHERE user_id=? ORDER BY last_seen_epoch DESC",
            (int(user_id),),
        ).fetchall()
    finally:
        conn.close()
    now = time.time()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["online"] = (now - float(item.get("last_seen_epoch") or 0)) < 180
        except (TypeError, ValueError):
            item["online"] = False
        item.pop("last_seen_epoch", None)
        result.append(item)
    return result


def _device_register_controller(user_id, name="SASES Web Controller"):
    controller_id = "ctl_" + secrets.token_hex(8)
    token = "local_sases_ctl_" + secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = _now()
    conn = _device_conn()
    try:
        conn.execute(
            "INSERT INTO local_controller_devices(user_id,controller_id,name,token_hash,status,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (int(user_id), controller_id, name or controller_id, token_hash, "active", now),
        )
        conn.commit()
    finally:
        conn.close()
    return {"controller_id": controller_id, "name": name or controller_id,
            "token": token, "created_at": now}


def _device_list_controllers(user_id):
    conn = _device_conn()
    try:
        rows = conn.execute(
            "SELECT controller_id,name,status,created_at,revoked_at "
            "FROM local_controller_devices WHERE user_id=? ORDER BY created_at DESC LIMIT 100",
            (int(user_id),),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def _device_revoke_controller(user_id, controller_id):
    now = _now()
    conn = _device_conn()
    try:
        cur = conn.execute(
            "UPDATE local_controller_devices SET status='revoked',revoked_at=? "
            "WHERE user_id=? AND controller_id=? AND status='active'",
            (now, int(user_id), str(controller_id)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _device_verify_controller(user_id, token):
    if not token:
        return None
    token_hash = hashlib.sha256(str(token).encode("utf-8")).hexdigest()
    conn = _device_conn()
    try:
        row = conn.execute(
            "SELECT controller_id,name FROM local_controller_devices "
            "WHERE user_id=? AND token_hash=? AND status='active' LIMIT 1",
            (int(user_id), token_hash),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {"controller_id": str(row["controller_id"]), "name": str(row["name"] or "")}


def _device_add_command(user_id, target_device, content, controller_id=""):
    now = _now()
    conn = _device_conn()
    try:
        cur = conn.execute(
            "INSERT INTO local_device_commands(user_id,source_device,target_device,content,"
            "status,created_at,updated_at,controller_id) VALUES(?,?,?,?, 'pending',?,?,?)",
            (int(user_id), "controller:" + str(controller_id or ""), str(target_device),
             str(content), now, now, str(controller_id or "")),
        )
        command_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    return {"id": command_id, "target_device": target_device, "content": content,
            "status": "pending", "created_at": now,
            "source_device": "controller:" + str(controller_id or ""),
            "controller_id": str(controller_id or "")}


def _device_list_commands(user_id, target_device="", status=""):
    conn = _device_conn()
    try:
        sql = ("SELECT id,source_device,target_device,content,status,result,progress,"
               "created_at,updated_at,controller_id FROM local_device_commands WHERE user_id=?")
        args = [int(user_id)]
        if target_device:
            sql += " AND target_device=?"
            args.append(target_device)
        if status:
            sql += " AND status=?"
            args.append(status)
        sql += " ORDER BY id ASC LIMIT 100"
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def _device_claim(user_id, command_id, device_id):
    now = _now()
    conn = _device_conn()
    try:
        cur = conn.execute(
            "UPDATE local_device_commands SET status='running',updated_at=?,claimed_at=? "
            "WHERE id=? AND user_id=? AND target_device=? AND status='pending'",
            (now, now, int(command_id), int(user_id), str(device_id)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _device_finish(user_id, command_id, status, result):
    now = _now()
    conn = _device_conn()
    try:
        cur = conn.execute(
            "UPDATE local_device_commands SET status=?,result=?,updated_at=?,finished_at=? "
            "WHERE id=? AND user_id=? AND status!='cancelled'",
            (str(status or "done"), str(result or "")[:4000000], now, now,
             int(command_id), int(user_id)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _device_cancel(user_id, command_id):
    now = _now()
    conn = _device_conn()
    try:
        cur = conn.execute(
            "UPDATE local_device_commands SET status='cancelled',updated_at=?,finished_at=? "
            "WHERE id=? AND user_id=? AND status IN ('pending','running')",
            (now, now, int(command_id), int(user_id)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _ensure_schema():
    conn = _connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS node_graphs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                graph_uid TEXT UNIQUE NOT NULL,
                owner_sases_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                graph_json TEXT NOT NULL DEFAULT '{}',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                conversation_id INTEGER
            );
            CREATE TABLE IF NOT EXISTS node_graph_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                graph_uid TEXT NOT NULL,
                owner_sases_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                graph_json TEXT NOT NULL DEFAULT '{}',
                source TEXT NOT NULL DEFAULT '',
                label TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE (graph_uid, version)
            );
            CREATE INDEX IF NOT EXISTS idx_node_graph_versions_graph
                ON node_graph_versions(graph_uid, version);
            """
        )
        conn.commit()
    finally:
        conn.close()


def _assets():
    return {
        "assets": [
            {"node_uid": "si.3d.box", "title": "3D 立方体", "published": True,
             "ports": {"in": [], "out": ["geometry"]},
             "config_fields": [{"name": "width", "label": "宽"}, {"name": "depth", "label": "深"}, {"name": "height", "label": "高"}]},
            {"node_uid": "si.output", "title": "最终输出", "published": True,
             "ports": {"in": ["any"], "out": []}, "config_fields": []},
            {"node_uid": "si.3d.render", "title": "3D 渲染视频", "published": True,
             "ports": {"in": ["geometry"], "out": ["video"]},
             "config_fields": [{"name": "frames", "label": "帧数"}, {"name": "fps", "label": "帧率"}]},
            {"node_uid": "si.capability.run", "title": "能力执行", "published": True,
             "ports": {"in": ["any"], "out": ["any"]},
             "config_fields": [{"name": "capability_id", "label": "能力 ID，例如 sases.artifact.inspect"},
                               {"name": "params", "label": "参数 JSON（可选）", "multiline": True}]},
            {"node_uid": "si.compose.video", "title": "图片音乐合成视频", "published": True,
             "ports": {"in": ["image", "audio"], "out": ["video"]},
             "config_fields": [{"name": "width", "label": "宽"}, {"name": "height", "label": "高"},
                               {"name": "fps", "label": "帧率"}, {"name": "fit", "label": "缩放 contain/cover/stretch"},
                               {"name": "background", "label": "背景色"}, {"name": "duration", "label": "总时长秒"},
                               {"name": "image_duration", "label": "每张图片秒"},
                               {"name": "audio_loop", "label": "循环音频 true/false"}]},
            {"node_uid": "si.image.load", "title": "图片加载", "published": True,
             "ports": {"in": [], "out": ["image"]}, "config_fields": [{"name": "path", "label": "图片路径"}]},
            {"node_uid": "si.image.crop", "title": "图片裁剪", "published": True,
             "ports": {"in": ["image"], "out": ["image"]},
             "config_fields": [{"name": "x", "label": "X"}, {"name": "y", "label": "Y"}, {"name": "width", "label": "宽"}, {"name": "height", "label": "高"}]},
            {"node_uid": "si.image.resize", "title": "图片缩放", "published": True,
             "ports": {"in": ["image"], "out": ["image"]},
             "config_fields": [{"name": "width", "label": "宽"}, {"name": "height", "label": "高"}]},
            {"node_uid": "si.image.adjust", "title": "图片调色", "published": True,
             "ports": {"in": ["image"], "out": ["image"]},
             "config_fields": [{"name": "brightness", "label": "亮度"}, {"name": "contrast", "label": "对比度"}, {"name": "saturation", "label": "饱和度"}]},
            {"node_uid": "si.image.mask", "title": "图片蒙版", "published": True,
             "ports": {"in": ["image"], "out": ["image"]},
             "config_fields": [{"name": "mask", "label": "蒙版路径"}, {"name": "invert", "label": "反转"}]},
            {"node_uid": "si.image.composite", "title": "图片合成", "published": True,
             "ports": {"in": [], "out": ["image"]}, "config_fields": [{"name": "layers", "label": "图层"}]},
            {"node_uid": "si.image.export", "title": "图片导出", "published": True,
             "ports": {"in": ["image"], "out": []},
             "config_fields": [{"name": "format", "label": "格式"}, {"name": "quality", "label": "质量"}]},
            {"node_uid": "si.agent", "title": "智能体", "published": True,
             "ports": {"in": [], "out": ["text"]},
             "config_fields": [{"name": "agent_id", "label": "智能体/模型 ID（留空使用主智能体）"},
                               {"name": "prompt", "label": "提示词", "multiline": True}]},
            {"node_uid": "si.subagent", "title": "子智能体", "published": True,
             "ports": {"in": [], "out": ["text"]},
             "config_fields": [{"name": "agent_id", "label": "智能体/模型 ID（留空使用主智能体）"},
                               {"name": "prompt", "label": "提示词", "multiline": True}]},
            {"node_uid": "si.music.score", "title": "乐谱", "published": True,
             "ports": {"in": [], "out": ["score"]},
             "config_fields": [{"name": "score", "label": "乐谱 JSON", "multiline": True}]},
            {"node_uid": "si.music.synth", "title": "音乐合成", "published": True,
             "ports": {"in": ["score"], "out": ["audio"]},
             "config_fields": [{"name": "output", "label": "输出路径（可选）"}]},
            {"node_uid": "si.music.render", "title": "音乐渲染", "published": True,
             "ports": {"in": ["score"], "out": ["audio"]},
             "config_fields": [{"name": "output", "label": "输出路径（可选）"}]},
            {"node_uid": "si.media.video.load", "title": "视频加载", "published": True,
             "ports": {"in": [], "out": ["video"]},
             "config_fields": [{"name": "path", "label": "视频路径"}]},
            {"node_uid": "si.media.audio.load", "title": "音频加载", "published": True,
             "ports": {"in": [], "out": ["audio"]},
             "config_fields": [{"name": "path", "label": "音频路径"}]},
            {"node_uid": "si.media.video.thumbnail", "title": "视频缩略图", "published": True,
             "ports": {"in": ["video"], "out": ["image"]},
             "config_fields": [{"name": "path", "label": "视频路径"}, {"name": "time", "label": "时间（秒）"}, {"name": "width", "label": "宽度"}]},
            {"node_uid": "si.media.video.load", "title": "视频加载", "published": True,
             "ports": {"in": [], "out": ["video"]}, "config_fields": [{"name": "path", "label": "视频路径"}]},
            {"node_uid": "si.media.audio.load", "title": "音频加载", "published": True,
             "ports": {"in": [], "out": ["audio"]}, "config_fields": [{"name": "path", "label": "音频路径"}]},
        ]
    }


def _default_graph():
    return {
        "graph_uid": "local-graph-1",
        "owner_sases_id": "local",
        "name": "本地图",
        "description": "SASES Remote-free local prototype graph",
        "status": "draft",
        "version": 1,
        "created_at": _now(),
        "updated_at": _now(),
        "conversation_id": None,
        "graph": {
            "schema_version": 2,
            "nodes": [
                {"id": "a", "node_type": "si.3d.box", "x": 0, "y": 0, "z": 0,
                 "config": {"width": 20, "depth": 20, "height": 20}},
                {"id": "o", "node_type": "si.output", "x": 220, "y": 0, "z": 0, "config": {}},
            ],
            "edges": [
                {"from": "a", "to": "o", "from_port": "geometry", "to_port": "any",
                 "from_slot": "geometry", "to_slot": "any"},
            ],
        },
    }


def _graph_row(row):
    d = dict(row)
    try:
        d["graph"] = json.loads(d.pop("graph_json", "{}") or "{}")
    except Exception:
        d["graph"] = {}
    return d


def _seed():
    conn = _connect()
    try:
        count = conn.execute("SELECT COUNT(*) FROM node_graphs").fetchone()[0]
        if count:
            return
        g = _default_graph()
        conn.execute(
            "INSERT INTO node_graphs(graph_uid,owner_sases_id,name,description,status,graph_json,version,created_at,updated_at,conversation_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (g["graph_uid"], "local", g["name"], g["description"], "draft",
             json.dumps(g["graph"], ensure_ascii=False), 1, g["created_at"], g["updated_at"], None),
        )
        _snapshot(conn, g["graph_uid"], 1, g["name"], g["description"], "draft",
                  json.dumps(g["graph"], ensure_ascii=False), "seed", "local")
        conn.commit()
    finally:
        conn.close()


def _snapshot(conn, graph_uid, version, name, description, status, graph_json, source="", label=""):
    conn.execute(
        "INSERT OR IGNORE INTO node_graph_versions"
        "(graph_uid,owner_sases_id,version,name,description,status,graph_json,source,label,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (graph_uid, "local", int(version), name or "", description or "", status or "draft",
         graph_json or "{}", source or "", label or "", _now()),
    )


def _counts():
    conn = _connect()
    try:
        graphs = conn.execute("SELECT COUNT(*) FROM node_graphs").fetchone()[0]
        versions = conn.execute("SELECT COUNT(*) FROM node_graph_versions").fetchone()[0]
        return {"node_graphs": graphs, "node_graph_versions": versions}
    finally:
        conn.close()


def _list_graphs():
    conn = _connect()
    try:
        rows = conn.execute("SELECT * FROM node_graphs ORDER BY updated_at DESC").fetchall()
        return [_graph_row(r) for r in rows]
    finally:
        conn.close()


def _get_graph(graph_uid):
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM node_graphs WHERE graph_uid=? AND owner_sases_id='local'",
            (graph_uid,),
        ).fetchone()
        return _graph_row(row) if row else None
    finally:
        conn.close()


def _create_graph(body):
    gid = "local-graph-" + secrets.token_hex(4)
    graph = body.get("graph") if isinstance(body.get("graph"), dict) else {"schema_version": 2, "nodes": [], "edges": []}
    now = _now()
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO node_graphs(graph_uid,owner_sases_id,name,description,status,graph_json,version,created_at,updated_at,conversation_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (gid, "local", body.get("name") or "本地图", body.get("description") or "",
             "draft", json.dumps(graph, ensure_ascii=False), 1, now, now, None),
        )
        _snapshot(conn, gid, 1, body.get("name") or "本地图", body.get("description") or "",
                  "draft", json.dumps(graph, ensure_ascii=False), "create", "")
        conn.commit()
    finally:
        conn.close()
    return _get_graph(gid)


def _apply_ops(graph, ops):
    nodes = graph.setdefault("nodes", [])
    edges = graph.setdefault("edges", [])
    by_id = {str(n.get("id")): n for n in nodes}
    for op in ops or []:
        kind = str(op.get("op") or "")
        if kind == "add_node":
            nid = str(op.get("id") or ("n" + str(len(nodes) + 1)))
            node = {"id": nid, "node_type": str(op.get("node_type") or "si.output"),
                    "x": op.get("x", 0), "y": op.get("y", 0), "z": op.get("z", 0),
                    "config": op.get("config") or {}}
            nodes.append(node)
            by_id[nid] = node
        elif kind == "remove":
            nid = str(op.get("id") or "")
            nodes[:] = [n for n in nodes if str(n.get("id")) != nid]
            edges[:] = [e for e in edges if str(e.get("from")) != nid and str(e.get("to")) != nid]
        elif kind == "update_node":
            nid = str(op.get("id") or "")
            if nid in by_id:
                by_id[nid]["config"] = op.get("config") or {}
        elif kind == "connect":
            edge = {"from": op.get("from"), "to": op.get("to"),
                    "from_port": op.get("from_port") or op.get("from_slot") or "out",
                    "to_port": op.get("to_port") or op.get("to_slot") or "in"}
            edge["from_slot"] = edge["from_port"]
            edge["to_slot"] = edge["to_port"]
            if not any(str(e.get("from")) == str(edge["from"]) and str(e.get("to")) == str(edge["to"]) for e in edges):
                edges.append(edge)
        elif kind == "disconnect":
            edges[:] = [e for e in edges if not (str(e.get("from")) == str(op.get("from")) and str(e.get("to")) == str(op.get("to")))]
    return graph


def _patch_graph(graph_uid, body):
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM node_graphs WHERE graph_uid=? AND owner_sases_id='local'",
            (graph_uid,),
        ).fetchone()
        if row is None:
            return None, 404, {"error": "graph not found"}
        if body.get("base_version") is not None and int(body.get("base_version")) != int(row["version"] or 1):
            return None, 409, {"error": "version conflict"}
        graph = json.loads(row["graph_json"] or "{}")
        graph = _apply_ops(graph, body.get("ops") or [])
        version = int(row["version"] or 1) + 1
        now = _now()
        encoded = json.dumps(graph, ensure_ascii=False)
        conn.execute(
            "UPDATE node_graphs SET graph_json=?,version=?,updated_at=? WHERE graph_uid=? AND owner_sases_id='local'",
            (encoded, version, now, graph_uid),
        )
        _snapshot(conn, graph_uid, version, row["name"], row["description"], row["status"],
                  encoded, "patch", "")
        conn.commit()
        return _get_graph(graph_uid), 200, None
    finally:
        conn.close()


def _update_graph(graph_uid, body):
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM node_graphs WHERE graph_uid=? AND owner_sases_id='local'",
            (graph_uid,),
        ).fetchone()
        if row is None:
            return None
        name = body.get("name", row["name"])
        description = body.get("description", row["description"])
        status = body.get("status", row["status"] or "draft")
        if status not in ("draft", "published"):
            status = "draft"
        graph = body.get("graph") if isinstance(body.get("graph"), dict) else json.loads(row["graph_json"] or "{}")
        version = int(row["version"] or 1) + 1
        now = _now()
        encoded = json.dumps(graph, ensure_ascii=False)
        conn.execute(
            "UPDATE node_graphs SET name=?,description=?,status=?,graph_json=?,version=?,updated_at=? "
            "WHERE graph_uid=? AND owner_sases_id='local'",
            (name or "", description or "", status, encoded, version, now, graph_uid),
        )
        _snapshot(conn, graph_uid, version, name, description, status, encoded, "update", "")
        conn.commit()
        return _get_graph(graph_uid)
    finally:
        conn.close()


def _delete_graph(graph_uid):
    conn = _connect()
    try:
        conn.execute("DELETE FROM node_graphs WHERE graph_uid=? AND owner_sases_id='local'", (graph_uid,))
        conn.execute("DELETE FROM node_graph_versions WHERE graph_uid=? AND owner_sases_id='local'", (graph_uid,))
        conn.commit()
    finally:
        conn.close()


def _list_versions(graph_uid):
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT version,name,description,status,source,label,created_at,graph_json "
            "FROM node_graph_versions WHERE graph_uid=? AND owner_sases_id='local' ORDER BY version DESC",
            (graph_uid,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["graph"] = json.loads(d.pop("graph_json", "{}") or "{}")
            out.append(d)
        return out
    finally:
        conn.close()


def _json_body(handler):
    try:
        length = int(handler.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        return json.loads(handler.rfile.read(length).decode("utf-8") or "{}")
    except Exception:
        return {}


def _form_body(handler):
    try:
        length = int(handler.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        raw = handler.rfile.read(length).decode("utf-8")
        return {k: (v[0] if v else "") for k, v in parse_qs(raw).items()}
    except Exception:
        return {}


def _send_json(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


_NATIVE_HZ_PATHS = {
    "/agi/notifications",
    "/agi/notifications/read",
    "/messages/conversations",
    "/devices/register",
    "/devices/heartbeat",
    "/devices/commands",
}
_NATIVE_HZ_COMMAND_RE = re.compile(r"^/devices/commands/[0-9]+/(claim|result)$")


def _native_hz_path_allowed(rel):
    if ".." in rel or not rel.startswith("/"):
        return False
    return rel in _NATIVE_HZ_PATHS or bool(_NATIVE_HZ_COMMAND_RE.match(rel))


def _proxy_hz_account(handler, method, path, parsed, body):
    """Relay same-account device/transfer APIs to HZ when the phone is bound.

    The HZ bearer token is read server-side from remote_hz_sources; the WebView
    never receives it. Without an HZ binding the caller falls back to local
    device/transfer tables.
    """
    if not (path == "/devices" or path.startswith("/devices/")
            or path == "/transfer" or path.startswith("/transfer/")
            or path.startswith("/agent/questions/")
            or path.startswith("/memory/")
            or path == "/messages/send"
            or path.startswith("/node-workspace/")
            or path.startswith("/node-graphs/")
            or path.startswith("/wisdom-space/")
            or path.startswith("/models/")
            or path.startswith("/upload/") or path.startswith("/uploads/")):
        return False
    try:
        base, token = _CORE._message_hub_source()
    except Exception:
        base, token = None, None
    if not base or not token:
        return False
    target = base + path + (("?" + parsed.query) if parsed.query else "")
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    controller = handler.headers.get("X-SASES-Controller-Token") or ""
    if controller:
        headers["X-SASES-Controller-Token"] = controller
    data = None
    if method in ("POST", "PUT", "PATCH"):
        data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(target, data=data, headers=headers, method=method)
    code = 502
    content_type = "application/json; charset=utf-8"
    raw = b'{"error":"HZ device/transfer proxy unavailable"}'
    try:
        _hz_timeout = 180 if (path.startswith("/upload/") or path.startswith("/uploads/")) else 25
        with urllib.request.urlopen(request, timeout=_hz_timeout) as response:
            code = int(getattr(response, "status", 200))
            raw = response.read()
            content_type = response.headers.get("Content-Type") or content_type
    except urllib.error.HTTPError as exc:
        code = int(exc.code)
        raw = exc.read() or b""
        content_type = (exc.headers.get("Content-Type") if exc.headers else None) or content_type
    except Exception:
        code = 502
    handler.send_response(code)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    if raw:
        handler.wfile.write(raw)
    return True


def _proxy_hz_stream_chat(handler, body):
    """Relay HZ /messages/stream SSE to the phone WebView without exposing tokens."""
    try:
        base, token = _CORE._message_hub_source()
    except Exception:
        base, token = None, None
    if not base or not token:
        return False
    content = str(body.get("content") or body.get("query") or "")
    if not content and not body.get("attachments"):
        _send_json(handler, 400, {"detail": "content 必填"})
        return True
    conversation_id = body.get("conversation_id") or 0
    if not conversation_id:
        conversation_id = _CORE.create_conversation("本地会话")
    try:
        upstream = _CORE.hz_stream_chat(
            conversation_id, content, body.get("attachments") or [])
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", "replace")[:500]
        except Exception:
            raw = ""
        _send_json(handler, int(exc.code), {"detail": raw or "HZ stream failed"})
        return True
    except Exception as exc:
        _send_json(handler, 503, {"detail": "HZ stream unavailable: " + str(exc)[:250]})
        return True
    if upstream is None:
        return False
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("X-Accel-Buffering", "no")
    handler.send_header("Connection", "close")
    handler.end_headers()
    try:
        while True:
            line = upstream.readline()
            if not line:
                break
            handler.wfile.write(line)
            handler.wfile.flush()
    except Exception:
        pass
    finally:
        try:
            upstream.close()
        except Exception:
            pass
    try:
        threading.Thread(target=_CORE.message_hub_sync_once, daemon=True).start()
    except Exception:
        pass
    return True


def _proxy_native_hz(handler, method, path, parsed, body):
    """Forward native background-service HZ API calls through Python's working TLS.

    The HZ bearer token comes from the caller and is never logged. Only the
    allowlisted background endpoints are proxyable, and the HZ base must be
    HTTPS. This is a transport fallback, not a TLS-verification bypass.
    """
    rel = path[len("/hz-bridge"):]
    if not _native_hz_path_allowed(rel):
        _send_json(handler, 404, {"error": "HZ bridge path not allowed"})
        return
    status = _CORE.remote_hz_status() or {}
    base = str(status.get("url") or "").rstrip("/")
    if not status.get("configured") or not status.get("enabled") or not base.startswith("https://"):
        _send_json(handler, 503, {"error": "HZ source not configured"})
        return
    authorization = handler.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        _send_json(handler, 401, {"error": "authorization required"})
        return
    target = base + rel + (("?" + parsed.query) if parsed.query else "")
    headers = {"Authorization": authorization, "Accept": "application/json"}
    data = None
    if method == "POST":
        data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(target, data=data, headers=headers, method=method)
    code = 502
    content_type = "application/json; charset=utf-8"
    raw = b'{"error":"HZ bridge unavailable"}'
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            code = int(getattr(response, "status", 200))
            raw = response.read()
            content_type = response.headers.get("Content-Type") or content_type
    except urllib.error.HTTPError as exc:
        code = int(exc.code)
        raw = exc.read() or b""
        content_type = (exc.headers.get("Content-Type") if exc.headers else None) or content_type
    except Exception:
        code = 502
        raw = b'{"error":"HZ bridge unavailable"}'
    handler.send_response(code)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    if raw:
        handler.wfile.write(raw)
    print("HZ_BRIDGE " + str(method) + " " + rel + " status=" + str(code), flush=True)


def _send_file(handler, path, mime):
    p = Path(path)
    size = p.stat().st_size
    start, end, status = 0, max(0, size - 1), 200
    rng = handler.headers.get("Range") or ""
    if rng.startswith("bytes=") and size:
        spec = rng[6:].split(",")[0]
        a, _, b = spec.partition("-")
        try:
            if not a:
                start = max(0, size - int(b))
            else:
                start = int(a)
                end = min(size - 1, int(b)) if b else size - 1
            if start > end or start >= size:
                raise ValueError("invalid range")
            status = 206
        except Exception:
            start, end, status = 0, size - 1, 200
    length = end - start + 1 if size else 0
    handler.send_response(status)
    handler.send_header("Content-Type", mime)
    handler.send_header("Accept-Ranges", "bytes")
    if status == 206:
        handler.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
    handler.send_header("Content-Length", str(length))
    handler.end_headers()
    if not size:
        return
    with open(p, "rb") as f:
        f.seek(start)
        remaining = length
        while remaining > 0:
            chunk = f.read(min(65536, remaining))
            if not chunk:
                break
            handler.wfile.write(chunk)
            remaining -= len(chunk)


def _send_bytes(handler, status, body, mime, filename=""):
    handler.send_response(status)
    handler.send_header("Content-Type", mime)
    handler.send_header("Content-Length", str(len(body)))
    if filename:
        handler.send_header("Content-Disposition", 'attachment; filename="' + filename.replace('"', "") + '"')
    handler.end_headers()
    handler.wfile.write(body)


def _list_graphs():
    return _CORE.list_graphs()


def _get_graph(graph_uid):
    return _CORE.get_graph(graph_uid)


def _create_graph(body):
    return _CORE.create_graph(body)


def _patch_graph(graph_uid, body):
    return _CORE.patch_graph(graph_uid, body)


def _update_graph(graph_uid, body):
    return _CORE.update_graph(graph_uid, body)


def _delete_graph(graph_uid):
    return _CORE.delete_graph(graph_uid)


def _list_versions(graph_uid):
    return _CORE.list_versions(graph_uid)


def _list_results(graph_uid):
    return _CORE.list_results(graph_uid)


def _get_run(graph_uid, run_id):
    return _CORE.get_run(graph_uid, run_id)


def _list_jobs(graph_uid):
    return _CORE.list_jobs(graph_uid)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        print("LOCAL_API GET " + path, flush=True)
        if _proxy_hz_account(self, "GET", path, parsed, None):
            return
        if path.startswith("/uploads/"):
            rel = path[len("/uploads/"):]
            if not rel or ".." in rel or "\\" in rel:
                self.send_error(403)
                return
            root = Path(os.environ.get("SASES_UPLOAD_DIR") or (Path(_DB).parent / "uploads" if _DB else "uploads"))
            f = root / rel
            if not f.is_file():
                self.send_error(404)
                return
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/hz-bridge/"):
            _proxy_native_hz(self, "GET", path, parsed, None)
            return
        if path in ("/", "/local_boot.html"):
            html = ("<!doctype html><html><head><meta charset='utf-8'>"
                    "<meta name='viewport' content='width=device-width,initial-scale=1'></head>"
                    "<body>loading<script>localStorage.removeItem('sases_token');"
                    "location.replace('/static/login.html');</script></body></html>")
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/local_app.html":
            html = ("<!doctype html><html><head><meta charset='utf-8'>"
                    "<meta name='viewport' content='width=device-width,initial-scale=1'></head>"
                    "<body>loading<script>"
                    "localStorage.removeItem('sases_token');"
                    "location.replace('/static/login.html');</script></body></html>")
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            if ".." in rel or _WWW is None:
                self.send_error(403 if ".." in rel else 404)
                return
            f = _WWW / rel
            if not f.is_file():
                self.send_error(404)
                return
            suffix = f.suffix.lower()
            ctype = {
                ".html": "text/html; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".mjs": "application/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".json": "application/json; charset=utf-8",
                ".webmanifest": "application/manifest+json; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".gif": "image/gif",
                ".webp": "image/webp",
                ".ico": "image/x-icon",
                ".woff": "font/woff",
                ".woff2": "font/woff2",
                ".ttf": "font/ttf",
                ".mp3": "audio/mpeg",
                ".wav": "audio/wav",
                ".mp4": "video/mp4",
            }.get(suffix, "application/octet-stream")
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/artifacts/"):
            rel = path[len("/artifacts/"):]
            if ".." in rel or _ARTIFACTS is None:
                self.send_error(403 if ".." in rel else 404)
                return
            f = Path(_ARTIFACTS) / rel
            if not f.is_file():
                self.send_error(404)
                return
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type",
                             "video/mp4" if f.suffix == ".mp4" else
                             "image/png" if f.suffix == ".png" else
                             "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/remote-hz/status":
            _send_json(self, 200, _CORE.remote_hz_status())
            return
        if path == "/self-update/feed":
            remote = _CORE.remote_hz_read("/static/apk_version.json", "")
            if remote is not None and remote.get("ok"):
                _send_json(self, 200, remote.get("data"))
            else:
                payload = {"error": (remote or {}).get("error") or "remote feed unavailable"}
                _send_json(self, (remote or {}).get("status") or 502, payload)
            return
        if path == "/self-update/apk":
            remote = _CORE.remote_hz_read("/static/apk_version.json", "")
            feed = remote.get("data") if remote is not None and remote.get("ok") else None
            base = str((_CORE.remote_hz_status() or {}).get("url") or "").rstrip("/")
            apk_url = str((feed or {}).get("url") or "").strip()
            if (not base or not apk_url.startswith(base + "/static/downloads/")
                    or not apk_url.endswith(".apk")):
                _send_json(self, 502, {"error": "invalid update url"})
                return
            try:
                request = urllib.request.Request(
                    apk_url, headers={"Accept": "application/octet-stream",
                                      "User-Agent": "SASES-LocalUpdate/1"})
                with urllib.request.urlopen(request, timeout=30) as upstream:
                    length = upstream.headers.get("Content-Length")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.android.package-archive")
                    if length:
                        self.send_header("Content-Length", length)
                    self.end_headers()
                    while True:
                        chunk = upstream.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except Exception as exc:
                try:
                    _send_json(self, 502, {"error": str(exc)[:200]})
                except Exception:
                    pass
            return
        if path in ("/devices", "/devices/controllers", "/devices/commands"):
            uid = _auth_user_id(self)
            if uid is None:
                _send_json(self, 401, {"detail": "invalid token"})
                return
            if path == "/devices":
                _send_json(self, 200, {"devices": _device_list(uid)})
                return
            if path == "/devices/controllers":
                _send_json(self, 200, {"controllers": _device_list_controllers(uid)})
                return
            query = parse_qs(parsed.query)
            target = (query.get("target_device") or [""])[0]
            status = (query.get("status") or [""])[0]
            _send_json(self, 200, {"commands": _device_list_commands(uid, target, status)})
            return
        if path in _CORE.remote_hz_allowed_paths():
            remote = _CORE.remote_hz_read(path, parsed.query)
            if remote is not None:
                if remote.get("ok"):
                    payload = remote.get("data")
                    if path == "/credits/balance" and isinstance(payload, dict):
                        payload = dict(payload)
                        payload["source"] = "hz_readonly"
                        payload["read_only"] = True
                    _send_json(self, remote.get("status") or 200, payload)
                else:
                    if path == "/credits/balance":
                        cached = _CORE.cached_remote_hz_credits()
                        if cached:
                            payload = dict(cached.get("payload") or {})
                            payload["source"] = "hz_cached"
                            payload["read_only"] = True
                            payload["cached"] = True
                            payload["as_of"] = cached.get("updated_at") or ""
                            _send_json(self, 200, payload)
                            return
                    _send_json(self, remote.get("status") or 502,
                               {"error": remote.get("error") or "remote HZ read failed",
                                "remote_hz": True})
                return
        if path == "/health":
            _send_json(self, 200, {"ok": True, "runtime": "python", "python": sys.version.split()[0],
                                   "platform": platform.platform(), "db": True, "counts": _counts()})
            return
        if path == "/version":
            _send_json(self, 200, {"version": "local-prototype-0.3", "mode": "local"})
            return
        if path == "/local/stats":
            _send_json(self, 200, _counts())
            return
        if path == "/capabilities":
            from core.services import capability_service as _cap
            _send_json(self, 200, {"capabilities": _cap.list_capabilities(), "protocol": _cap.PROTOCOL})
            return
        if path.startswith("/capabilities/jobs/"):
            from core.services import node_job_service as _cap_jobs
            job = _cap_jobs.get_job(path[len("/capabilities/jobs/"):])
            if job is None:
                _send_json(self, 404, {"error": "job not found"})
            else:
                _send_json(self, 200, {"job": job})
            return
        if path == "/features":
            # CDK is off and the product rule is that all content is open.
            # The stored/future CDK gates are not active in this local build.
            _send_json(self, 200, {"flags": {"node_editor": True, "merchant_nodes": True,
                                             "marketplace": True, "credit_redeem": True}, "enforce": False})
            return
        if path == "/node-assets":
            base = list(_assets().get("assets") or [])
            by_uid = {str(item.get("node_uid") or ""): item for item in base}
            try:
                for item in _CORE.list_assets():
                    uid = str(item.get("node_uid") or "")
                    if uid and uid not in by_uid:
                        merged = dict(item)
                        merged.setdefault("published", True)
                        merged.setdefault("ports", {"in": [], "out": []})
                        merged.setdefault("config_fields", [])
                        by_uid[uid] = merged
            except Exception:
                pass
            _send_json(self, 200, {"assets": list(by_uid.values())})
            return
        if path == "/node-workspace/info":
            _send_json(self, 200, _CORE.workspace_info())
            return
        if path == "/node-workspace/manifests":
            _send_json(self, 200, {"manifests": _CORE.list_node_manifests()})
            return
        if path == "/node-workspace/recommend":
            _send_json(self, 200, {"items": _CORE.recommend_nodes(20)})
            return
        if path.startswith("/node-workspace/manifests/"):
            node_uid = path[len("/node-workspace/manifests/"):]
            item = _CORE.get_node_manifest(node_uid)
            if item is None:
                _send_json(self, 404, {"error": "manifest not found"})
            else:
                _send_json(self, 200, item)
            return
        if path.startswith("/node-workspace/content/") and path.endswith("/bundle"):
            node_uid = path[len("/node-workspace/content/"):-len("/bundle")]
            try:
                data = _CORE.get_node_content(node_uid)
                content = data.get("content") or {}
                items = content.get("items") or []
                buf = io.BytesIO()
                used = set()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                    z.writestr("content.json", json.dumps(data, ensure_ascii=False, indent=2))
                    for idx, item in enumerate(items):
                        mid = str(item.get("id") or "")
                        if not mid:
                            continue
                        try:
                            fp, _mime = _CORE.resolve_media(node_uid, mid, "local")
                        except Exception:
                            continue
                        name = Path(str(item.get("name") or mid)).name or ("item_" + str(idx))
                        if name in used:
                            name = str(idx) + "_" + name
                        used.add(name)
                        z.write(fp, arcname=name)
                _send_bytes(self, 200, buf.getvalue(), "application/zip", "sases-content.zip")
            except Exception as exc:
                _send_json(self, 409, {"error": str(exc)[:300]})
            return
        if path.startswith("/node-workspace/content/"):
            node_uid = path[len("/node-workspace/content/"):]
            try:
                _send_json(self, 200, _CORE.get_node_content(node_uid))
            except Exception as exc:
                _send_json(self, 409, {"error": str(exc)[:300]})
            return
        if path.startswith("/node-workspace/public-content/"):
            node_uid = path[len("/node-workspace/public-content/"):]
            try:
                _send_json(self, 200, _CORE.get_node_content(node_uid))
            except Exception as exc:
                _send_json(self, 404, {"error": str(exc)[:300]})
            return
        if path.startswith("/node-workspace/availability/"):
            node_uid = path[len("/node-workspace/availability/"):]
            try:
                _send_json(self, 200, _CORE.get_node_availability(node_uid))
            except Exception as exc:
                _send_json(self, 404, {"error": str(exc)[:300]})
            return
        if path == "/node-workspace/reviews":
            status = (parse_qs(parsed.query).get("status") or ["pending"])[0]
            try:
                _send_json(self, 200, {"reviews": _CORE.list_node_reviews(status)})
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)[:300]})
            return
        if path.startswith("/node-workspace/preview/"):
            rest = path[len("/node-workspace/preview/"):].split("/", 1)
            if len(rest) == 2:
                node_uid, media_id = rest
                token = (parse_qs(parsed.query).get("token") or [""])[0]
                try:
                    reader = _CORE.verify_media_token(token, node_uid, media_id)
                    out = _CORE.preview_media(reader, node_uid, media_id)
                except PermissionError as exc:
                    _send_json(self, 403, {"error": str(exc)})
                    return
                except KeyError:
                    _send_json(self, 404, {"error": "media not found"})
                    return
                except Exception as exc:
                    _send_json(self, 400, {"error": str(exc)[:300]})
                    return
                _send_json(self, 200, out)
                return
        if path.startswith("/node-workspace/media/"):
            rest = path[len("/node-workspace/media/"):].split("/", 1)
            if len(rest) == 2:
                node_uid, media_id = rest
                token = (parse_qs(parsed.query).get("token") or [""])[0]
                try:
                    reader = _CORE.verify_media_token(token, node_uid, media_id)
                    fp, mime = _CORE.resolve_media(node_uid, media_id, reader)
                except PermissionError as exc:
                    _send_json(self, 403, {"error": str(exc)})
                    return
                except KeyError:
                    _send_json(self, 404, {"error": "media not found"})
                    return
                except Exception as exc:
                    _send_json(self, 400, {"error": str(exc)[:300]})
                    return
                _send_file(self, fp, mime)
                return
        if path == "/wisdom-space/sync/status":
            _send_json(self, 200, _CORE.wisdom_sync_status())
            return
        if path == "/models/list":
            _send_json(self, 200, {"models": _CORE.list_models()})
            return
        if path.startswith("/models/") and path.endswith("/refs"):
            model_id = path[len("/models/"):-len("/refs")].strip("/")
            refs = _CORE.get_model_refs(model_id)
            if refs is None:
                _send_json(self, 404, {"detail": "model not found"})
            else:
                _send_json(self, 200, {"refs": refs})
            return
        if path.startswith("/node-graphs/artifacts/") and path.endswith("/content"):
            aid = path[len("/node-graphs/artifacts/"):-len("/content")]
            art = _CORE.get_artifact(aid)
            if not art:
                _send_json(self, 404, {"error": "artifact not found"})
                return
            fp = Path(str(art.get("path") or ""))
            try:
                fp.resolve().relative_to(Path(_ARTIFACTS).resolve())
            except Exception:
                _send_json(self, 403, {"error": "artifact path denied"})
                return
            if not fp.is_file():
                _send_json(self, 404, {"error": "artifact file missing"})
                return
            _send_file(self, fp, mimetypes.guess_type(str(fp))[0] or "application/octet-stream")
            return
        if path == "/node-graphs/media/preview":
            raw = (parse_qs(parsed.query).get("path") or [""])[0]
            fp = Path(str(raw or ""))
            try:
                fp.resolve().relative_to(Path(_ARTIFACTS).resolve())
            except Exception:
                _send_json(self, 403, {"error": "media path denied"})
                return
            if not fp.is_file():
                _send_json(self, 404, {"error": "media file missing"})
                return
            _send_file(self, fp, mimetypes.guess_type(str(fp))[0] or "application/octet-stream")
            return
        if path == "/node-graphs":
            _send_json(self, 200, {"graphs": _list_graphs()})
            return
        if path.startswith("/node-graphs/"):
            rest = path[len("/node-graphs/"):].split("/")
            gid = rest[0]
            g = _get_graph(gid)
            if g is None:
                _send_json(self, 404, {"error": "graph not found"})
                return
            if len(rest) == 1:
                _send_json(self, 200, g)
                return
            sub = "/".join(rest[1:])
            if sub == "results":
                _send_json(self, 200, {"results": _list_results(gid)})
                return
            if sub == "chat":
                _send_json(self, 200, {"messages": []})
                return
            if sub.startswith("runs/"):
                row = _get_run(gid, sub[len("runs/"):])
                if row is None:
                    _send_json(self, 404, {"error": "run not found"})
                else:
                    _send_json(self, 200, row)
                return
            if sub == "runs":
                _send_json(self, 200, {"runs": []})
                return
            if sub == "jobs":
                _send_json(self, 200, {"jobs": _list_jobs(gid)})
                return
            if sub == "versions":
                _send_json(self, 200, {"versions": _list_versions(gid)})
                return
            if sub == "quote":
                _send_json(self, 200, {"estimated_cost": 0.0, "items": []})
                return
            _send_json(self, 200, {"ok": True})
            return
        if path == "/node-trust/readonly-writes":
            _send_json(self, 200, {"writes": []})
            return
        if path == "/node-trust/cluster-state":
            _send_json(self, 200, {"mode": "normal", "large_hubs": 1, "small_hubs": 0, "standalone": True})
            return
        if path == "/scene/objects":
            _send_json(self, 200, {"objects": _CORE.scene_objects()})
            return
        if path == "/local/identity":
            _send_json(self, 200, {"mode": "local", "user": _CORE.local_profile(),
                                   "user_id": _CORE.local_user_id()})
            return
        if path == "/auth/me":
            authz = self.headers.get("Authorization") or ""
            token = authz[7:].strip() if authz.lower().startswith("bearer ") else ""
            data = _CORE.auth_from_token(token) if token else None
            if data is None:
                _send_json(self, 401, {"detail": "invalid token"})
            else:
                _send_json(self, 200, {"mode": "local", **data})
            return
        if path == "/group/list":
            _send_json(self, 200, {"groups": []})
            return
        if path == "/messages/protocol":
            _send_json(self, 200, {"protocol": "local", "version": 1, "features": {}})
            return
        if path == "/tools/capsules":
            _send_json(self, 200, {"capsules": []})
            return
        if path == "/devices/identity":
            _send_json(self, 200, {"device_id": "local-webview", "user_id": _CORE.local_user_id()})
            return
        if path == "/agents/list":
            _send_json(self, 200, {"agents": _CORE.list_agents()})
            return
        if path == "/agents/primary":
            _send_json(self, 200, _CORE.primary_agent())
            return
        if path == "/user/profile":
            _send_json(self, 200, {"user": _CORE.local_profile()})
            return
        if path == "/user/personality":
            _send_json(self, 200, _CORE.get_personality())
            return
        if path == "/onboarding/status":
            _send_json(self, 200, {"completed": True, "onboarding_completed": "[]"})
            return
        if path == "/wisdom-space/nodes":
            _send_json(self, 200, {"nodes": _CORE.wisdom_nodes()})
            return
        if path == "/credits/balance":
            # HZ is the only authoritative source for the displayed balance.
            # Use the last successful HZ value if the live source is unavailable;
            # never fall back to a desktop snapshot (the historical 3.0 cache)
            # or the local prototype user's credits.
            cached = _CORE.cached_remote_hz_credits()
            if cached:
                payload = dict(cached.get("payload") or {})
                payload["source"] = "hz_cached"
                payload["read_only"] = True
                payload["cached"] = True
                payload["as_of"] = cached.get("updated_at") or ""
                _send_json(self, 200, payload)
            else:
                _send_json(self, 503, {"error": "HZ credit source unavailable",
                                       "source": "hz_unavailable", "read_only": True})
            return
        if path == "/yunchong/tasks":
            _send_json(self, 200, {"tasks": _CORE.map_cache().get("tasks") or []})
            return
        if path == "/yunchong/refresh-info":
            refresh = _CORE.map_cache().get("refresh") or {}
            _send_json(self, 200, {"next_refresh_seconds": int(refresh.get("next_refresh_seconds") or 900)})
            return
        if path == "/base/facilities":
            _send_json(self, 200, {"facilities": _CORE.map_cache().get("facilities") or []})
            return
        if path == "/pet/list":
            _send_json(self, 200, {"pets": _CORE.map_cache().get("pets") or []})
            return
        if path in ("/local/conversations", "/messages/conversations"):
            _send_json(self, 200, {"conversations": _CORE.list_conversations(),
                                   "user_id": _CORE.local_user_id()})
            return
        for prefix in ("/local/conversations/", "/messages/conversations/"):
            if path.startswith(prefix):
                parts = path[len(prefix):].strip("/").split("/")
                if len(parts) == 2 and parts[1] == "messages":
                    q = parse_qs(parsed.query)
                    limit = int((q.get("limit") or ["50"])[0])
                    offset = int((q.get("offset") or ["0"])[0])
                    rows = _CORE.get_messages(parts[0], limit, offset)
                    if rows is None:
                        _send_json(self, 404, {"error": "conversation not found"})
                    else:
                        _send_json(self, 200, {"messages": rows})
                    return
        _send_json(self, 404, {"error": "not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        print("LOCAL_API POST " + path, flush=True)
        if path == "/token":
            form = _form_body(self)
            data = _CORE.login_user(form.get("username"), form.get("password"))
            if data is None:
                _send_json(self, 401, {"detail": "用户名或密码错误"})
            else:
                _send_json(self, 200, data)
            return
        body = _json_body(self)
        if _proxy_hz_account(self, "POST", path, parsed, body):
            return
        if path.startswith("/agent/questions/") and path.endswith("/answer"):
            try:
                _qid = int(path.split("/")[3])
                from core.services import agent_question_service as _aqs
                _q = _aqs.get(_qid)
                if not _q:
                    _send_json(self, 404, {"detail": "question not found"})
                    return
                if _q.get("status") != "pending":
                    _send_json(self, 400, {"detail": "question already answered"})
                    return
                _answer = str(body.get("answer") or "")
                _aqs.answer(_qid, _answer)
                if _q.get("run_id") and _q.get("tool_call_id"):
                    from core.services import execution_gateway
                    _res = asyncio.run(execution_gateway.resume_after_ask(
                        _q["run_id"], _q["tool_call_id"], _answer))
                    _content = str((_res or {}).get("content") or "")
                    if _content:
                        _CORE.add_message(int(_q["conversation_id"]), "assistant", _content)
                    _send_json(self, 200, {"status": "ok", "resumed": True,
                                           "assistant_reply": _content})
                else:
                    _send_json(self, 200, {"status": "ok", "resumed": False})
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)[:300]})
            return
        if path in ("/upload/file", "/upload/image"):
            try:
                _send_json(self, 200, _local_upload(body, image=path.endswith("/image")))
            except Exception as exc:
                _send_json(self, 400, {"success": False, "error": str(exc)[:300]})
            return
        if path.startswith("/hz-bridge/"):
            _proxy_native_hz(self, "POST", path, parsed, body)
            return
        if path.startswith("/devices"):
            uid = _auth_user_id(self)
            if uid is None:
                _send_json(self, 401, {"detail": "invalid token"})
                return
            if path == "/devices/register":
                _send_json(self, 200, _device_register(
                    uid, str(body.get("device_id") or ""),
                    str(body.get("name") or ""), str(body.get("device_type") or "desktop")))
                return
            if path == "/devices/heartbeat":
                _send_json(self, 200, _device_heartbeat(
                    uid, str(body.get("device_id") or "")))
                return
            if path == "/devices/controllers":
                _send_json(self, 200, _device_register_controller(
                    uid, str(body.get("name") or "SASES Web Controller")))
                return
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[0] == "devices" and parts[1] == "controllers" and parts[3] == "revoke":
                _send_json(self, 200, {"ok": _device_revoke_controller(uid, parts[2])})
                return
            if path == "/devices/commands":
                content = str(body.get("content") or "").strip()
                target = str(body.get("target_device") or "").strip()
                if not content or not target:
                    _send_json(self, 400, {"detail": "target_device and content required"})
                    return
                controller = _device_verify_controller(
                    uid, self.headers.get("X-SASES-Controller-Token") or "")
                if not controller:
                    _send_json(self, 403, {"detail": "controller authentication required"})
                    return
                item = _device_add_command(
                    uid, target, content, controller["controller_id"])
                _send_json(self, 200, {"status": "queued", "command": item})
                return
            if len(parts) == 4 and parts[0] == "devices" and parts[1] == "commands":
                cmd_id = parts[2]
                try:
                    cmd_id_int = int(cmd_id)
                except (TypeError, ValueError):
                    _send_json(self, 400, {"detail": "invalid command id"})
                    return
                if parts[3] == "claim":
                    query = parse_qs(parsed.query)
                    device_id = (query.get("device_id") or [""])[0]
                    if not device_id:
                        _send_json(self, 400, {"detail": "device_id required"})
                        return
                    _send_json(self, 200, {"ok": _device_claim(uid, cmd_id_int, device_id)})
                    return
                if parts[3] == "result":
                    _send_json(self, 200, {"ok": _device_finish(
                        uid, cmd_id_int, str(body.get("status") or "done"),
                        str(body.get("result") or ""))})
                    return
                if parts[3] == "cancel":
                    _send_json(self, 200, {"ok": _device_cancel(uid, cmd_id_int)})
                    return
        if path == "/remote-hz/config":
            try:
                _send_json(self, 200, _CORE.configure_remote_hz(
                    body.get("url") or "", body.get("token") or "", body.get("enabled", True)))
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)})
            return
        if path == "/remote-hz/clear":
            _send_json(self, 200, _CORE.clear_remote_hz())
            return
        if path == "/remote-hz/snapshot/sync":
            _send_json(self, 200, _CORE.remote_hz_snapshot_sync_once())
            return
        if path == "/auth/hz-login":
            username = body.get("username")
            password = body.get("password")
            try:
                os.environ.setdefault("SASES_HUB_URL", _HZ_DEFAULT_URL)
                data = _CORE.login_with_hub(username, password)
                _send_json(self, 200, data)
            except Exception as exc:
                _send_json(self, int(getattr(exc, "status_code", 401) or 401),
                           {"detail": str(exc)[:300]})
            return
        if path == "/auth/hz-register":
            try:
                os.environ.setdefault("SASES_HUB_URL", _HZ_DEFAULT_URL)
                data = _CORE.register_with_hub(
                    body.get("username"), body.get("password"), body.get("email") or "")
                _send_json(self, 200, data)
            except Exception as exc:
                _send_json(self, int(getattr(exc, "status_code", 401) or 401),
                           {"detail": str(exc)[:300]})
            return
        if path == "/auth/hz-reset-password":
            try:
                os.environ.setdefault("SASES_HUB_URL", _HZ_DEFAULT_URL)
                data = _CORE.reset_password_with_hub(
                    body.get("username"), body.get("email"), body.get("new_password"))
                _send_json(self, 200, data)
            except Exception as exc:
                _send_json(self, int(getattr(exc, "status_code", 401) or 401),
                           {"detail": str(exc)[:300]})
            return
        if path in ("/auth/register", "/auth/login"):
            username = body.get("username")
            password = body.get("password")
            data = _CORE.register_user(username, password) if path == "/auth/register" else _CORE.login_user(username, password)
            if data is None:
                _send_json(self, 409 if path == "/auth/register" else 401,
                           {"detail": "用户名已存在或注册失败" if path == "/auth/register" else "用户名或密码错误"})
            else:
                _send_json(self, 200, data)
            return
        if path == "/wisdom-space/snapshot/import":
            try:
                _send_json(self, 200, _CORE.import_wisdom_snapshot(body))
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)})
            return
        if path == "/wisdom-space/sync/source":
            try:
                _send_json(self, 200, _CORE.configure_wisdom_sync(
                    body.get("url") or "", body.get("token") or "", body.get("owner") or "",
                    body.get("interval_seconds") or 30, body.get("enabled", True),
                    body.get("push_url") or "",
                ))
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)})
            return
        if path == "/wisdom-space/sync/run":
            _send_json(self, 200, _CORE.wisdom_sync_run())
            return
        if path == "/wisdom-space/sync/source/clear":
            _send_json(self, 200, _CORE.clear_wisdom_sync_source())
            return
        if path == "/wisdom-space/sync/trust/reset":
            _send_json(self, 200, _CORE.reset_wisdom_trust())
            return
        if path.startswith("/node-workspace/share/"):
            node_uid = path[len("/node-workspace/share/"):]
            try:
                manifest = _CORE.get_node_manifest(node_uid)
            except Exception:
                manifest = None
            if not manifest:
                _send_json(self, 404, {"error": "manifest not found"})
                return
            if str(manifest.get("visibility") or "public") != "public":
                _send_json(self, 403, {"error": "content is not public"})
                return
            host = self.headers.get("Host") or "127.0.0.1:8765"
            base = (os.environ.get("SASES_PUBLIC_BASE_URL") or ("http://" + host)).rstrip("/")
            share_url = base + "/static/content_view.html?node_uid=" + quote(node_uid, safe="")
            _send_json(self, 200, {"node_uid": node_uid, "share_url": share_url})
            return
        if path.startswith("/node-workspace/reviews/"):
            rest = path[len("/node-workspace/reviews/"):].strip("/").split("/")
            if len(rest) == 2 and rest[1] in ("approve", "reject"):
                try:
                    _send_json(self, 200, _CORE.review_node(rest[0], rest[1], body.get("note") or ""))
                except KeyError as exc:
                    _send_json(self, 404, {"error": str(exc)})
                except Exception as exc:
                    _send_json(self, 400, {"error": str(exc)[:300]})
                return
        if path.startswith("/node-workspace/graphs/"):
            rest = path[len("/node-workspace/graphs/"):].strip("/").split("/")
            gid = rest[0] if rest else ""
            if len(rest) == 2 and rest[1] == "publish":
                try:
                    result = _CORE.publish_graph(gid, body)
                except Exception as exc:
                    _send_json(self, 400, {"error": str(exc)})
                    return
                if result is None:
                    _send_json(self, 404, {"error": "graph not found"})
                else:
                    _send_json(self, 200, result)
                return
            if len(rest) == 2 and rest[1] == "unpublish":
                try:
                    _send_json(self, 200, _CORE.unpublish_graph(gid))
                except Exception as exc:
                    _send_json(self, 400, {"error": str(exc)})
                return
        if path == "/models/local":
            model = _CORE.save_local_model(body.get("node_url"), body.get("model_name"), body.get("name") or "")
            if model is None:
                _send_json(self, 400, {"detail": "node_url 和 model_name 必填"})
            else:
                _send_json(self, 200, {"model": model})
            return
        if path == "/models/api-key":
            model = _CORE.save_api_model(body.get("provider"), body.get("api_key"), body.get("model_name") or "", body.get("name") or "", body.get("base_url") or "")
            if model is None:
                _send_json(self, 400, {"detail": "provider 和 api_key 必填"})
            else:
                _send_json(self, 200, {"model": model})
            return
        if path.startswith("/models/") and path.endswith("/test"):
            model_id = path[len("/models/"):-len("/test")].strip("/")
            try:
                result = _CORE.test_model(model_id)
            except Exception as exc:
                _send_json(self, 400, {"detail": str(exc)[:300]})
                return
            if result is None:
                _send_json(self, 404, {"detail": "model not found"})
            else:
                _send_json(self, 200, result)
            return
        if path == "/messages/stream":
            if _proxy_hz_stream_chat(self, body):
                return
        if path in ("/messages/stream", "/messages/send"):
            content = body.get("content") or body.get("query") or ""
            if not content:
                _send_json(self, 400, {"detail": "content 必填"})
                return
            try:
                data = _CORE.chat_reply(body.get("conversation_id"), content, body.get("agent_id") or "",
                                        attachments=body.get("attachments") or [])
                _send_json(self, 200, data)
            except ValueError as exc:
                _send_json(self, 503, {"detail": str(exc)})
            return
        if path == "/node-assets/user":
            try:
                item = _CORE.create_user_component(
                    body.get("slug") or "", body.get("title") or "",
                    body.get("description") or "", body.get("config") or {})
                _send_json(self, 200, {"asset": item})
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)[:300]})
            return
        if path.startswith("/capabilities/") and path.endswith("/run"):
            cap_id = path[len("/capabilities/"):-len("/run")]
            from core.services import capability_service as _cap
            try:
                result = _cap.run_capability(_CORE.local_user_id(), cap_id,
                                             body.get("inputs") or [], body.get("params") or {},
                                             body.get("graph_uid") or "", body.get("node_id") or "")
                _send_json(self, 200, result)
            except KeyError as exc:
                _send_json(self, 404, {"error": str(exc)})
            except PermissionError as exc:
                _send_json(self, 403, {"error": str(exc)})
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)[:300]})
            return
        if path.startswith("/capabilities/") and path.endswith("/submit"):
            cap_id = path[len("/capabilities/"):-len("/submit")]
            from core.services import capability_service as _cap
            try:
                job = _cap.submit_capability(_CORE.local_user_id(), cap_id,
                                             body.get("inputs") or [], body.get("params") or {},
                                             body.get("graph_uid") or "", body.get("node_id") or "")
                threading.Thread(target=_cap.execute_submitted_job, args=(job["job_id"],), daemon=True).start()
                _send_json(self, 200, {"ok": True, "job": job})
            except KeyError as exc:
                _send_json(self, 404, {"error": str(exc)})
            except PermissionError as exc:
                _send_json(self, 403, {"error": str(exc)})
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)[:300]})
            return
        if path.startswith("/capabilities/jobs/") and path.endswith("/cancel"):
            job_id = path[len("/capabilities/jobs/"):-len("/cancel")]
            from core.services import capability_service as _cap
            try:
                _send_json(self, 200, {"job": _cap.cancel_job(job_id)})
            except KeyError as exc:
                _send_json(self, 404, {"error": str(exc)})
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)[:300]})
            return
        if path == "/node-graphs":
            _send_json(self, 200, _create_graph(body))
            return
        if path in ("/local/conversations", "/messages/conversations"):
            cid = _CORE.create_conversation(body.get("title") or "本地会话")
            _send_json(self, 200, {"id": cid, "title": body.get("title") or "本地会话",
                                   "user_id": _CORE.local_user_id()})
            return
        for prefix in ("/local/conversations/", "/messages/conversations/"):
            if path.startswith(prefix):
                parts = path[len(prefix):].strip("/").split("/")
                if len(parts) == 2 and parts[1] == "messages":
                    msg = _CORE.add_message(
                        parts[0], body.get("sender") or "user", body.get("content") or "",
                        body.get("attachments") or [],
                    )
                    if msg is None:
                        _send_json(self, 404, {"error": "conversation not found"})
                    else:
                        _send_json(self, 200, {"message": msg})
                    return
        if path.startswith("/node-graphs/"):
            rest = path[len("/node-graphs/"):].split("/")
            gid = rest[0]
            if _get_graph(gid) is None:
                _send_json(self, 404, {"error": "graph not found"})
                return
            sub = "/".join(rest[1:])
            if sub == "patch":
                graph, status, error = _patch_graph(gid, body)
                _send_json(self, status, graph if graph is not None else error)
                return
            if sub == "run":
                nodes = (_get_graph(gid).get("graph") or {}).get("nodes") or []
                _send_json(self, 200, {"plan": [{"node_type": n.get("node_type")} for n in nodes],
                                       "estimated_cost": 0.0, "dry_run": True})
                return
            if sub == "run-async":
                started = _CORE.start_run(gid, _CORE.local_user_id())
                if started is None:
                    _send_json(self, 404, {"error": "graph not found"})
                else:
                    _send_json(self, 200, started)
                return
            if sub in ("chat", "chat/append"):
                _send_json(self, 200, {"ok": True, "messages": []})
                return
            if sub == "chat/main":
                _send_json(self, 200, {"reply": "本地模式暂未接入 AGI"})
                return
            _send_json(self, 404, {"error": "not found"})
            return
        _send_json(self, 404, {"error": "not found"})

    def do_PATCH(self):
        parsed = urlparse(self.path)
        path = parsed.path
        print("LOCAL_API PATCH " + path, flush=True)
        if path.startswith("/models/"):
            rest = path[len("/models/"):].strip("/").split("/")
            model_id = rest[0] if rest else ""
            body = _json_body(self)
            if len(rest) == 2 and rest[1] == "share":
                result = _CORE.update_model_share(model_id, body)
            elif len(rest) == 1:
                result = _CORE.update_model(model_id, body)
            else:
                _send_json(self, 404, {"detail": "not found"})
                return
            if result is None:
                _send_json(self, 404, {"detail": "model not found or nothing to update"})
            else:
                _send_json(self, 200, result)
            return
        if path.startswith("/scene/objects/"):
            parts = path[len("/scene/objects/"):].strip("/").split("/")
            if len(parts) == 2 and parts[1] == "visibility":
                body = _json_body(self)
                try:
                    result = _CORE.set_scene_visibility(parts[0], body.get("field") or "", body.get("value"))
                except (KeyError, ValueError) as exc:
                    _send_json(self, 404 if isinstance(exc, KeyError) else 400, {"error": str(exc)})
                    return
                _send_json(self, 200, result)
                return
        if not path.startswith("/node-graphs/"):
            _send_json(self, 404, {"error": "not found"})
            return
        gid = path[len("/node-graphs/"):].split("/")[0]
        updated = _update_graph(gid, _json_body(self))
        if updated is None:
            _send_json(self, 404, {"error": "graph not found"})
            return
        _send_json(self, 200, updated)

    def do_PUT(self):
        parsed = urlparse(self.path)
        path = parsed.path
        print("LOCAL_API PUT " + path, flush=True)
        if path == "/user/personality":
            try:
                body = _json_body(self)
                _send_json(self, 200, _CORE.set_personality(
                    body.get("mode") or "default", body.get("custom") or "",
                    body.get("avatar") or ""))
            except Exception as exc:
                _send_json(self, 400, {"error": str(exc)[:300]})
            return
        _send_json(self, 404, {"error": "not found"})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if _proxy_hz_account(self, "DELETE", path, parsed, None):
            return
        if path.startswith("/models/"):
            model_id = path[len("/models/"):].strip("/").split("/")[0]
            result = _CORE.delete_model(model_id)
            if result is None:
                _send_json(self, 404, {"detail": "model not found"})
            else:
                _send_json(self, 200, result)
            return
        if not path.startswith("/node-graphs/"):
            _send_json(self, 404, {"error": "not found"})
            return
        gid = path[len("/node-graphs/"):].split("/")[0]
        _delete_graph(gid)
        _send_json(self, 200, {"ok": True})


def start(www_dir=None, db_path=None, port=8765):
    global _server, _WWW, _DB, _CORE, _ARTIFACTS
    if www_dir:
        _WWW = Path(str(www_dir))
    if db_path:
        _DB = str(db_path)
    else:
        _DB = os.path.join(os.getcwd(), "local_sases.db")
    try:
        _jwt_path = os.path.join(os.path.dirname(os.path.abspath(_DB)) or os.getcwd(), ".jwt_secret")
        if not os.path.exists(_jwt_path) or os.path.getsize(_jwt_path) == 0:
            with open(_jwt_path, "w", encoding="utf-8") as _jwt_file:
                _jwt_file.write(secrets.token_urlsafe(48))
            try:
                os.chmod(_jwt_path, 0o600)
            except OSError:
                pass
        os.environ.setdefault("SASES_JWT_SECRET_FILE", _jwt_path)
    except OSError:
        pass
    import local_core
    import hive_receiver
    local_core.init(_DB)
    local_core.start_wisdom_sync_loop()
    local_core.start_remote_hz_credit_sync_loop()
    local_core.start_remote_hz_model_sync_loop()
    local_core.start_remote_hz_snapshot_sync_loop()
    hive_receiver.start()
    _CORE = local_core
    _ARTIFACTS = local_core.artifacts_dir()
    if _server is None:
        _server = ThreadingHTTPServer(("127.0.0.1", int(port)), Handler)
        threading.Thread(target=_server.serve_forever, daemon=True).start()
    return "python_local_node_editor_sqlite_" + str(int(port))
