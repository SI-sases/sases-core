"""Node catalog: official read-only nodes and user-owned nodes."""
from __future__ import annotations

import json
import re
import time
from typing import Any

from core.db import db_cursor
from core.services import game_character_library

OFFICIAL = (
    ("si.yunchong", "云宠战役", "官方云宠节点"),
    ("si.task", "任务", "官方任务节点"),
    ("si.agent", "智能体", "官方智能体节点"),
    ("si.subagent", "子智能体", "官方子智能体节点"),
    ("si.tool", "工具", "官方工具节点"),
    ("si.credit", "积分", "官方积分节点"),
    ("si.knowledge", "知识库", "官方知识节点"),
    ("si.market", "市场", "官方市场节点"),
    ("si.user", "用户", "官方用户节点"),
    ("si.media.audio.load", "音频加载", "插件节点：音频加载"),
    ("si.media.audio.trim", "音频裁剪", "插件节点：音频裁剪"),
    ("si.media.video.load", "视频加载", "插件节点：视频加载"),
    ("si.media.video.export", "视频导出", "插件节点：视频导出"),
    ("si.media.video.trim", "视频裁剪", "媒体节点：裁剪视频"),
    ("si.media.video.transcode", "视频转码", "媒体节点：转码/缩放"),
    ("si.media.video.thumbnail", "视频缩略图", "媒体节点：生成缩略图"),
    ("si.document.read", "文档读取", "文档节点：docx/xlsx/pptx/pdf"),
    ("si.document.write", "文档生成", "文档节点：docx/xlsx/pptx"),
    ("si.image.load", "图片加载", "图片节点：加载图片输入"),
    ("si.image.crop", "图片裁剪", "图片节点：裁剪"),
    ("si.image.resize", "图片缩放", "图片节点：缩放"),
    ("si.image.export", "图片导出", "图片节点：导出"),
    ("si.image.mask", "图片蒙版", "图片节点：蒙版"),
    ("si.image.composite", "图片合成", "图片节点：图层合成"),
    ("si.image.adjust", "图片调色", "图片节点：亮度/对比度/饱和度"),
    ("si.media.audio.concat", "音频拼接", "媒体节点：拼接音频"),
    ("si.media.video.concat", "视频拼接", "媒体节点：拼接视频"),
    ("si.media.video.extract_audio", "抽取音频", "媒体节点：从视频抽音轨"),
    ("si.media.video.mux_audio", "混入音频", "媒体节点：视频加音轨"),
("si.media.audio_to_video", "音频转视频", "媒体节点：音频生成视频"),
    ("si.midi.device.input", "MIDI 输入", "MIDI 设备：键盘输入（未启用）"),
    ("si.midi.device.output", "MIDI 输出", "MIDI 设备：输出（未启用）"),
    ("si.audio.device.input", "音频输入", "音频设备：输入（未启用）"),
    ("si.audio.device.output", "音频输出", "音频设备：输出（未启用）"),
    ("si.music.project", "编曲工程", "音乐节点：轨道/音源插槽/工程"),
    ("si.music.score", "乐谱", "音乐节点：可编辑乐谱"),
    ("si.music.synth", "音乐合成", "音乐节点：乐谱转 WAV"),
    ("si.music.render", "音乐渲染", "音乐节点：渲染 WAV"),
    ("si.music.instrument", "音源插槽", "音乐节点：外部音源，不内置音色"),
    ("si.music.midi.import", "MIDI 导入", "音乐节点：导入标准 MIDI"),
    ("si.music.midi.export", "MIDI 导出", "音乐节点：导出标准 MIDI"),
    ("si.3d.box", "3D 立方体", "3D 节点：生成立方体 STL"),
    ("si.3d.import", "3D 导入", "3D 节点：导入 STL/OBJ"),
    ("si.3d.image", "3D 图片浮雕", "3D 节点：图片转 STL"),
    ("si.3d.transform", "3D 变换", "3D 节点：缩放/移动上游几何"),
    ("si.3d.export", "3D 导出", "3D 节点：导出 STL/OBJ/GLB"),
    ("si.3d.render", "3D 渲染视频", "3D 节点：把上游几何渲染为 MP4"),
    ("si.music.audio.load", "音乐加载", "音乐节点：加载音乐音频文件"),
    ("si.music.audio.export", "音乐导出", "音乐节点：导出音乐音频文件"),
    ("si.compose.video", "图片音乐合成视频", "组合节点：图片/图片序列与音乐合成视频"),
    ("si.capability.run", "能力执行", "能力节点：调用已注册的本地/外部 worker"),
    ("si.output", "最终输出", "最终结果输出节点"),
    ("si.group", "组节点", "内联子图组节点"),
)

# Game framework nodes.  These are deliberately generic: YunChong is the first
# game graph, not a hardcoded page.
OFFICIAL = OFFICIAL + (
    ("si.color.value", "颜色值", "颜色：十六进制颜色，输出 color"),
    ("si.color.palette", "主题色板", "颜色：背景/卡片/文字/强调色，输出 palette"),
    ("si.color.mix", "颜色混合", "颜色：混合两个颜色"),
    ("si.game.root", "游戏根节点", "游戏：连接主题/布局/导航并产出 game"),
    ("si.game.layout", "游戏布局", "游戏：排列多个子节点"),
    ("si.game.panel", "游戏面板", "游戏：卡片/面板容器"),
    ("si.game.text", "游戏文本", "游戏：文本节点"),
    ("si.game.image", "游戏图片", "游戏：图片节点"),
    ("si.game.button", "游戏按钮", "游戏：按钮节点"),
    ("si.game.nav", "游戏导航", "游戏：底部/侧边导航"),
    ("si.game.station", "基地站房", "游戏：站房展示节点"),
    ("si.game.audio", "游戏音乐", "游戏：把音乐节点音频接入游戏循环播放"),
) + tuple(
    (item["node_uid"], item["name"], "云宠角色库：只有身份和头像")
    for item in game_character_library.CHARACTERS
)
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


_SCHEMA_READY = False


def ensure_schema() -> None:
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    with db_cursor(commit=True) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_catalog (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                node_uid TEXT UNIQUE NOT NULL,
                owner_sases_id TEXT NOT NULL DEFAULT '',
                node_type TEXT NOT NULL DEFAULT 'user',
                scope TEXT NOT NULL DEFAULT 'user',
                title TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                version INTEGER NOT NULL DEFAULT 1,
                locked INTEGER NOT NULL DEFAULT 0,
                editable INTEGER NOT NULL DEFAULT 1,
                derived_from TEXT NOT NULL DEFAULT '',
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        for uid, title, desc in OFFICIAL:
            cur.execute(
                "INSERT OR IGNORE INTO node_catalog(node_uid,owner_sases_id,node_type,scope,title,description,version,locked,editable,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (uid, "", "official", "official", title, desc, 1, 1, 0, _now(), _now()),
            )
    # Asset-backed catalogs are primary; keep official assets in sync so new
    # official nodes (for example si.output) are visible in the palette too.
    try:
        from core.services import node_asset_store
        for uid, title, desc in OFFICIAL:
            if not node_asset_store.get(uid):
                node_asset_store.upsert({
                    "node_uid": uid,
                    "owner_sases_id": "",
                    "scope": "official",
                    "title": title,
                    "visibility": "public",
                    "node_type": "official",
                    "config_json": json.dumps({"description": desc}, ensure_ascii=False),
                    "locked": True,
                    "editable": False,
                })
    except Exception:
        pass
    _SCHEMA_READY = True


def _row(r: Any) -> dict:
    d = dict(r)
    try:
        d["config"] = json.loads(d.pop("config_json", "{}") or "{}")
    except Exception:
        d["config"] = {}
    d["locked"] = bool(d.get("locked"))
    d["editable"] = bool(d.get("editable"))
    return d


FORCE_CATALOG = False


def _assets_primary() -> bool:
    import os
    if FORCE_CATALOG:
        return False
    return os.environ.get("SASES_NODE_ASSETS_PRIMARY", "1").lower() in ("1", "true", "yes")


def _asset_node(row: dict) -> dict:
    import json as _json
    try:
        config = _json.loads(row.get("config_json") or "{}")
    except Exception:
        config = {}
    return {"node_uid": row.get("node_uid"), "owner_sases_id": row.get("owner_sases_id", ""),
            "scope": row.get("scope", ""), "title": row.get("title", ""), "version": int(row.get("version") or 1),
            "node_type": row.get("node_type", ""), "config": config, "locked": bool(row.get("locked")),
            "editable": bool(row.get("editable", True)), "derived_from": row.get("derived_from", "")}


def list_nodes(owner_sases_id: str = "", include_official: bool = True) -> list[dict]:
    ensure_schema()
    if _assets_primary():
        try:
            from core.services import node_asset_store
            rows = node_asset_store.list_for(owner_sases_id)
            if rows:
                return [_asset_node(r) for r in rows]
        except Exception:
            pass
    with db_cursor() as cur:
        if include_official and owner_sases_id:
            cur.execute("SELECT * FROM node_catalog WHERE scope='official' OR owner_sases_id=? ORDER BY scope DESC, node_uid", (owner_sases_id,))
        elif owner_sases_id:
            cur.execute("SELECT * FROM node_catalog WHERE owner_sases_id=? ORDER BY node_uid", (owner_sases_id,))
        else:
            cur.execute("SELECT * FROM node_catalog WHERE scope='official' ORDER BY node_uid")
        return [_row(r) for r in cur.fetchall()]


def get_node(node_uid: str) -> dict | None:
    ensure_schema()
    if _assets_primary():
        try:
            from core.services import node_asset_store
            r = node_asset_store.get(node_uid)
            if r:
                return _asset_node(r)
        except Exception:
            pass
    with db_cursor() as cur:
        cur.execute("SELECT * FROM node_catalog WHERE node_uid=?", (node_uid,))
        r = cur.fetchone()
        return _row(r) if r else None


def create_user_node(owner_sases_id: str, slug: str, title: str = "", description: str = "", config: dict | None = None, derived_from: str = "") -> dict:
    ensure_schema()
    slug = (slug or "").strip().lower()
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    if not owner_sases_id:
        raise ValueError("owner required")
    uid = f"u.{owner_sases_id}.{slug}"
    from core.services import node_asset_store
    if node_asset_store.get(uid):
        raise ValueError("node already exists")
    node_asset_store.upsert({"node_uid": uid, "owner_sases_id": owner_sases_id, "scope": "user", "title": title or slug,
                             "visibility": "private", "version": 1, "published": False, "node_type": "user",
                             "config_json": json.dumps(config or {}, ensure_ascii=False), "derived_from": derived_from})
    return get_node(uid) or {}

def update_user_node(owner_sases_id: str, node_uid: str, fields: dict) -> dict:
    n = get_node(node_uid)
    if not n:
        raise KeyError("not found")
    if n.get("scope") == "official" or n.get("locked") or not n.get("editable"):
        raise PermissionError("official node is read-only")
    if n.get("owner_sases_id") != owner_sases_id:
        raise PermissionError("not owner")
    from core.services import node_asset_store
    old = node_asset_store.get(node_uid) or {}
    merged = dict(old)
    merged.update({"title": str(fields.get("title", n.get("title") or "")),
                   "config_json": json.dumps(fields.get("config", n.get("config") or {}), ensure_ascii=False),
                   "version": int(n.get("version") or old.get("version") or 1) + 1,
                   "scope": old.get("scope") or "user", "owner_sases_id": owner_sases_id,
                   "node_type": old.get("node_type") or "user"})
    node_asset_store.upsert(merged)
    return get_node(node_uid) or {}

def delete_user_node(owner_sases_id: str, node_uid: str) -> None:
    n = get_node(node_uid)
    if not n:
        raise KeyError("not found")
    if n.get("scope") == "official" or n.get("locked"):
        raise PermissionError("official node is read-only")
    if n.get("owner_sases_id") != owner_sases_id:
        raise PermissionError("not owner")
    # Refuse physical deletion while any graph still references this node.
    try:
        from core.db import db_cursor
        used = 0
        with db_cursor() as cur:
            cur.execute("SELECT graph_json FROM node_graphs")
            for row in cur.fetchall():
                try:
                    gj = json.loads(row["graph_json"] if isinstance(row, dict) else row[0] or "{}")
                except Exception:
                    continue
                for node in (gj.get("nodes") or []):
                    if str((node or {}).get("node_type") or "") == str(node_uid):
                        used += 1
                        break
        if used:
            raise ValueError("node is used by " + str(used) + " graph(s)")
    except ValueError:
        raise
    except Exception:
        pass
    from core.services import node_asset_store
    node_asset_store.delete(node_uid)

def fork_official(owner_sases_id: str, source_uid: str, slug: str, title: str = "") -> dict:
    src = get_node(source_uid)
    if not src or src.get("scope") != "official":
        raise ValueError("official node required")
    return create_user_node(owner_sases_id, slug, title or (src.get("title", "") + " 副本"), src.get("description", ""), src.get("config") or {}, source_uid)


def create_external_node(owner_sases_id: str, kind: str, slug: str, title: str = "", endpoint: str = "", stake: float = 0) -> dict:
    from core.services import node_kind_service
    allowed = {k["name"]: k for k in node_kind_service.list_kinds()}
    if kind not in ("merchant", "game", "mini", "exchange"):
        raise ValueError("invalid external kind")
    if not allowed.get(kind, {}).get("enabled"):
        raise ValueError("node kind disabled")
    slug = (slug or "").strip().lower()
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    uid = kind + "." + owner_sases_id + "." + slug
    ensure_schema()
    from core.services import node_asset_store
    if node_asset_store.get(uid):
        raise ValueError("node already exists")
    published = not bool(allowed.get(kind, {}).get("requires_review"))
    node_asset_store.upsert({"node_uid": uid, "owner_sases_id": owner_sases_id, "scope": kind, "title": title or slug,
                             "visibility": "public", "version": 1, "published": published, "node_type": kind,
                             "config_json": json.dumps({"endpoint": endpoint}, ensure_ascii=False)})
    if allowed.get(kind, {}).get("requires_stake"):
        try:
            if float(stake or 0) <= 0:
                raise ValueError("stake required")
            from core.services import credit_stake_service
            with db_cursor() as _cur:
                _cur.execute("SELECT id FROM users WHERE sases_id=?", (owner_sases_id,))
                _u = _cur.fetchone()
            if not _u:
                raise ValueError("owner not found")
            credit_stake_service.create(int(_u["id"]), float(stake), 30, uid, "external node stake")
        except Exception:
            node_asset_store.delete(uid)
            raise

    return get_node(uid) or {}
