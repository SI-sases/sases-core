import asyncio
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

_ngs = None
_scene = None
_catalog = None
_geometry = None
_jobs = None
_artifacts = None
_image = None
_user_service = None
_conversations = None
_local_user = None
_local_conv = None
_auth = None
_security = None
_chat = None
_wisdom = None
_workspace = None
_music = None
_wisdom_snapshot = None
_wisdom_sync_thread_started = False
_content_poll_started = False
_remote_hz_credit_sync_started = False
_remote_hz_model_sync_started = False
_remote_hz_snapshot_sync_started = False
_message_hub_sync_started = False
_MESSAGE_HUB_LOCK = threading.Lock()
_MESSAGE_HUB_PUSH_PATH = "/messages/hub/push"
_MESSAGE_HUB_EXPORT_PATH = "/messages/hub/export"
_MESSAGE_HUB_BATCH = 500
_MESSAGE_HUB_CONV_BATCH = 200
_MESSAGE_HUB_MAX_PAGES = 5


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _secure_encrypt(value):
    value = str(value or "")
    if not value:
        return ""
    try:
        from java import jclass
        result = str(jclass("com.sases.mobile.SecureStore").encrypt(value))
        if result:
            return result
    except Exception:
        pass
    return _security.encrypt_api_key(value)


def _secure_decrypt(value):
    value = str(value or "")
    if not value:
        return ""
    if value.startswith("v1:"):
        try:
            from java import jclass
            return str(jclass("com.sases.mobile.SecureStore").decrypt(value))
        except Exception:
            return ""
    try:
        return _security.decrypt_api_key(value)
    except Exception:
        return ""


def _image_out(suffix=".png"):
    return str(_artifacts / ("img_" + secrets.token_hex(8) + suffix))


def _default_graph():
    return {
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
    }


def _ensure_run_schema():
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_graph_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                graph_uid TEXT NOT NULL,
                node_id TEXT NOT NULL,
                run_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL,
                UNIQUE(graph_uid,node_id)
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_graph_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT UNIQUE NOT NULL,
                graph_uid TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                result_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                finished_at TEXT NOT NULL DEFAULT '',
                parent_run_id TEXT NOT NULL DEFAULT '',
                conversation_id INTEGER
            )
        """)


def _create_local_chat_run(cid, goal, budget_tokens):
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO supervisor_runs(user_id, conversation_id, supervisor_id, goal, status, "
            "current_round, max_rounds, history, task_type, budget_tokens, role, depth, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (int(_local_user), int(cid), "sases_assistant", str(goal or ""), "running",
             0, 1, "[]", "chat", int(budget_tokens or 0), "main", 0, _now()),
        )
        return int(cur.lastrowid)


def init(db_path):
    global _ngs, _scene, _catalog, _geometry, _jobs, _artifacts, _image
    global _user_service, _conversations, _local_user, _local_conv, _auth, _security, _chat, _wisdom, _workspace, _music, _wisdom_snapshot
    os.environ["SASES_DB_PATH"] = str(db_path)
    from core import db as core_db
    from core import auth_service, security
    core_db.init_db()
    _auth = auth_service
    _security = security
    from core.services import (
        chat_service,
        geometry_service,
        image_edit_service,
        node_catalog_service,
        node_graph_service,
        node_job_service,
        scene_object_service,
        user_service,
        wisdom_space_service,
        node_workspace_service,
        music_service,
        wisdom_snapshot_service,
    )
    from core.services.message import conversations as message_conversations
    _catalog = node_catalog_service
    _scene = scene_object_service
    _ngs = node_graph_service
    _geometry = geometry_service
    _jobs = node_job_service
    _image = image_edit_service
    _image._out = _image_out
    _user_service = user_service
    _conversations = message_conversations
    _chat = chat_service
    _wisdom = wisdom_space_service
    _workspace = node_workspace_service
    _music = music_service
    _wisdom_snapshot = wisdom_snapshot_service
    _artifacts = Path(db_path).resolve().parent / "artifacts"
    _artifacts.mkdir(parents=True, exist_ok=True)
    os.chdir(str(Path(db_path).resolve().parent))
    os.environ["SASES_NODE_WORKSPACE"] = str(Path(db_path).resolve().parent / "node_workspace")
    os.environ["SASES_CAPABILITY_ARTIFACTS"] = str(_artifacts)
    os.environ["SASES_CAPABILITY_WORKSPACE"] = str(Path(db_path).resolve().parent / "node_workspace")
    os.environ["SASES_CAPABILITY_ASSETS"] = str(Path(db_path).resolve().parent / "www" / "static")
    _files_root = Path(db_path).resolve().parent
    (_files_root / "data").mkdir(parents=True, exist_ok=True)
    (_files_root / "uploads").mkdir(parents=True, exist_ok=True)
    os.environ["SASES_UPLOAD_DIR"] = str(_files_root / "uploads")
    os.environ["SASES_CAPABILITY_WORKERS_FILE"] = str(_files_root / "data" / "capability_workers.json")
    (Path(db_path).resolve().parent / "node_workspace").mkdir(parents=True, exist_ok=True)
    _geometry.ARTIFACTS = _artifacts
    import local_video
    _geometry._render_stl_video = local_video.render_stl_video
    node_catalog_service.ensure_schema()
    scene_object_service.ensure_schema()
    node_graph_service.ensure_schema()
    node_job_service.ensure_schema()
    try:
        from core.services import capability_service as _capsvc
        import threading as _cap_threading
        _cap_threading.Thread(target=_capsvc.recover_capability_jobs_sync, daemon=True).start()
    except Exception:
        pass
    _ensure_run_schema()
    with core_db.db_cursor(commit=True) as cur:
        row = cur.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
        if row:
            _local_user = int(row["id"])
        else:
            cur.execute(
                "INSERT INTO users(username,password_hash,sases_id,credits) VALUES(?,?,?,?)",
                ("local", "", "local", 0),
            )
            _local_user = int(cur.lastrowid)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id INTEGER PRIMARY KEY,
                primary_agent_id TEXT,
                primary_agent_name TEXT,
                updated_at TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_personality (
                user_id INTEGER PRIMARY KEY,
                mode TEXT NOT NULL DEFAULT 'default',
                custom TEXT NOT NULL DEFAULT '',
                avatar TEXT NOT NULL DEFAULT ''
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS wisdom_sync_sources (
                id INTEGER PRIMARY KEY CHECK(id=1),
                url TEXT NOT NULL,
                token_encrypted TEXT NOT NULL DEFAULT '',
                owner_sases_id TEXT NOT NULL DEFAULT '',
                push_url TEXT NOT NULL DEFAULT '',
                interval_seconds INTEGER NOT NULL DEFAULT 30,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_sync_at TEXT NOT NULL DEFAULT '',
                last_status TEXT NOT NULL DEFAULT '',
                last_error TEXT NOT NULL DEFAULT '',
                last_result TEXT NOT NULL DEFAULT '',
                last_revision TEXT NOT NULL DEFAULT '',
                last_event_cursor TEXT NOT NULL DEFAULT ''
            )
        """)
        try:
            cur.execute("ALTER TABLE wisdom_sync_sources ADD COLUMN last_revision TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE wisdom_sync_sources ADD COLUMN last_event_cursor TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE wisdom_sync_sources ADD COLUMN push_url TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass
        setting = cur.execute("SELECT primary_agent_id FROM user_settings WHERE user_id=?", (_local_user,)).fetchone()
        if not setting or not setting["primary_agent_id"]:
            model = cur.execute(
                "SELECT id,name FROM model_configs WHERE user_id=? ORDER BY created_at DESC LIMIT 1",
                (_local_user,),
            ).fetchone()
            if model:
                cur.execute(
                    "INSERT INTO user_settings(user_id,primary_agent_id,primary_agent_name,updated_at) "
                    "VALUES(?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(user_id) DO UPDATE SET "
                    "primary_agent_id=excluded.primary_agent_id, primary_agent_name=excluded.primary_agent_name, "
                    "updated_at=CURRENT_TIMESTAMP",
                    (_local_user, model["id"], model["name"] or ""),
                )
    existing = _conversations.list_conversations(_local_user)
    _local_conv = int(existing[0]["id"]) if existing else int(
        _conversations.create_conversation(_local_user, title="本地会话")
    )
    if not node_graph_service.list_graphs("local"):
        node_graph_service.create_graph(
            "local",
            "本地图",
            "SASES Remote-free local prototype graph",
            _default_graph(),
        )
    start_content_poll_loop()
    return "real_core_ready"


def list_graphs():
    return _ngs.list_graphs("local")


def get_graph(graph_uid):
    return _ngs.get_graph("local", graph_uid)


def create_graph(body):
    graph = body.get("graph") if isinstance(body.get("graph"), dict) else {"schema_version": 2, "nodes": [], "edges": []}
    return _ngs.create_graph("local", body.get("name") or "本地图", body.get("description") or "", graph)


def patch_graph(graph_uid, body):
    current = _ngs.get_graph("local", graph_uid)
    if current is None:
        return None, 404, {"error": "graph not found"}
    base = body.get("base_version", current.get("version") or 1)
    try:
        out = _ngs.apply_patch("local", graph_uid, int(base), body.get("ops") or [])
        return out, 200, None
    except _ngs.VersionConflict as exc:
        return None, 409, {"error": str(exc) or "version conflict"}
    except ValueError as exc:
        return None, 400, {"error": str(exc)}


def update_graph(graph_uid, body):
    if _ngs.get_graph("local", graph_uid) is None:
        return None
    try:
        return _ngs.update_graph("local", graph_uid, body)
    except ValueError as exc:
        return {"error": str(exc)}


def delete_graph(graph_uid):
    _ngs.delete_graph("local", graph_uid)


def list_versions(graph_uid):
    return _ngs.list_versions("local", graph_uid)


def scene_objects():
    rows = _scene.list_objects("local", include_unpublished=True)
    return sorted(rows, key=lambda item: str(item.get("updated_at") or ""), reverse=True)


def set_scene_visibility(object_id, field, value):
    return _scene.set_visibility("local", int(object_id), str(field or ""), bool(value))


def create_user_component(slug, title="", description="", config=None):
    return _catalog.create_user_node("local", str(slug or ""), str(title or ""),
                                     str(description or ""), config or {})


def get_personality():
    options = [
        {"id": "default", "label": "默认"},
        {"id": "gentle", "label": "温柔共情"},
        {"id": "fish", "label": "软萌大肥鱼"},
        {"id": "humor", "label": "幽默搭子"},
        {"id": "direct", "label": "直接高效"},
        {"id": "professional", "label": "专业理性"},
    ]
    mode, custom, avatar = "default", "", ""
    try:
        from core.db import db_cursor
        with db_cursor() as cur:
            row = cur.execute("SELECT * FROM user_personality WHERE user_id=?", (int(_local_user or 0),)).fetchone()
            if row:
                mode = str(row["mode"] or "default")
                custom = str(row["custom"] or "")
                avatar = str(row["avatar"] or "")
    except Exception:
        pass
    label = "自定义" if mode == "custom" else next((x["label"] for x in options if x["id"] == mode), "默认")
    return {"mode": mode, "custom": custom, "avatar": avatar, "label": label,
            "options": options, "personality": custom or mode, "profile": {}}


def set_personality(mode="default", custom="", avatar=""):
    from core.db import db_cursor
    mode = str(mode or "default").strip()
    if mode not in ("default", "gentle", "fish", "humor", "direct", "professional", "custom"):
        mode = "default"
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO user_personality(user_id,mode,custom,avatar) VALUES(?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET mode=excluded.mode,custom=excluded.custom,avatar=excluded.avatar",
            (int(_local_user or 0), mode, str(custom or ""), str(avatar or "")),
        )
    return get_personality()


def list_assets():
    nodes = _catalog.list_nodes("local", include_official=True)
    out = []
    for n in nodes:
        item = dict(n)
        item.setdefault("ports", {"in": [], "out": []})
        item.setdefault("config_fields", [])
        out.append(item)
    return out


def artifacts_dir():
    return str(_artifacts)


def _order(graph):
    nodes = {str(n.get("id")): n for n in (graph.get("nodes") or []) if n.get("id")}
    edges = graph.get("edges") or []
    indeg = {nid: 0 for nid in nodes}
    for e in edges:
        a, b = str(e.get("from") or ""), str(e.get("to") or "")
        if a in nodes and b in nodes:
            indeg[b] += 1
    queue = [nid for nid, d in indeg.items() if d == 0]
    order = []
    while queue:
        nid = queue.pop(0)
        order.append(nid)
        for e in edges:
            if str(e.get("from") or "") == nid:
                b = str(e.get("to") or "")
                if b in indeg:
                    indeg[b] -= 1
                    if indeg[b] == 0:
                        queue.append(b)
    if len(order) != len(nodes):
        raise ValueError("graph has a cycle")
    return order, nodes, edges


def _upstream(nid, edges, by_result):
    out = []
    for e in edges:
        if str(e.get("to") or "") == str(nid) and str(e.get("from") or "") in by_result:
            out.append(by_result[str(e.get("from"))])
    return out


def _execute_node(graph_uid, nid, node, edges, by_result, user_id=0):
    ntype = str(node.get("node_type") or "")
    cfg = node.get("config") or {}
    if ntype == "si.task":
        return {"id": nid, "type": ntype, "ok": True, "skipped": True}
    if ntype == "si.output":
        upstream = _upstream(nid, edges, by_result)
        if not upstream:
            raise ValueError("si.output requires an input")
        src = upstream[0]
        source = src.get("result")
        final = {"source_id": src.get("id"), "source_type": src.get("type"), "final": source}
        if isinstance(source, dict):
            for key in ("output", "path", "artifact_id", "url", "format", "text", "result", "artifacts"):
                if key in source and key not in final:
                    final[key] = source[key]
        return {"id": nid, "type": ntype, "ok": True, "result": final, "final": True}
    if ntype == "si.image.load":
        raw_path = str(cfg.get("path") or "").strip()
        if not raw_path:
            raise ValueError("si.image.load requires config.path")
        image_path = Path(raw_path)
        if not image_path.is_file():
            raise ValueError("image not found")
        return {"id": nid, "type": ntype, "ok": True,
                "result": {"output": str(image_path), "url": "", "format": image_path.suffix.lower().lstrip(".")}}
    if ntype in ("si.agent", "si.subagent"):
        prompt = str(cfg.get("prompt") or "").strip()
        if not prompt:
            raise ValueError(ntype + " requires config.prompt")
        agent_id = str(cfg.get("agent_id") or "").strip()
        if agent_id:
            reply = asyncio.run(_chat.call_agent_chat(_local_user, agent_id, prompt))
        else:
            reply = asyncio.run(_chat.call_default_agent_chat(_local_user, prompt))
        return {"id": nid, "type": ntype, "ok": True, "result": str(reply)[:2000],
                "agent_id": agent_id}
    if ntype.startswith("si.image."):
        local_cfg = dict(cfg)
        if not local_cfg.get("path"):
            for e in edges:
                if str(e.get("to") or "") == nid and str(e.get("from") or "") in by_result:
                    src = (by_result[str(e.get("from") or "")] or {}).get("result") or {}
                    local_cfg["path"] = src.get("output") or src.get("path") or ""
                    break
        job = _jobs.create_job(graph_uid, nid, ntype, user_id)
        _jobs.update_job(job["job_id"], status="running", progress=5)
        try:
            out = _image.run_node(ntype, local_cfg)
            art = _jobs.register_file(out.get("output") or "", graph_uid, nid, user_id, "image", out.get("format") or "png")
            out["artifact_id"] = art["artifact_id"]
            out["job_id"] = job["job_id"]
            _jobs.update_job(job["job_id"], status="succeeded", progress=100)
            return {"id": nid, "type": ntype, "ok": True, "result": out,
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
        except Exception as exc:
            _jobs.update_job(job["job_id"], status="failed", error=str(exc))
            return {"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300],
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
    if ntype == "si.compose.video":
        images = []
        audio = ""
        raw_images = cfg.get("images") or []
        if isinstance(raw_images, str):
            raw_images = [raw_images]
        for p in raw_images:
            if str(p or "").strip():
                images.append(str(p))
        audio = str(cfg.get("audio") or "").strip()
        for src in _upstream(nid, edges, by_result):
            res = (src or {}).get("result") if isinstance(src, dict) else None
            if not isinstance(res, dict):
                continue
            p = str(res.get("output") or res.get("path") or "").strip()
            if not p:
                continue
            ext = os.path.splitext(p)[1].lower()
            if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
                images.append(p)
            elif ext in (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac") and not audio:
                audio = p
        if not images:
            raise ValueError("si.compose.video requires at least one image input")
        job = _jobs.create_job(graph_uid, nid, ntype, user_id)
        _jobs.update_job(job["job_id"], status="running", progress=5)
        try:
            from java import jclass
            context = jclass("android.app.ActivityThread").currentApplication()
            if context is None:
                raise RuntimeError("Android application context unavailable")
            transformer = jclass("com.sases.mobile.LocalMediaTransformer")
            output = str(cfg.get("output") or "").strip() or str(_artifacts / ("compose_" + secrets.token_hex(8) + ".mp4"))
            image_list = jclass("java.util.ArrayList")()
            for p in images:
                image_list.add(p)
            audio_loop = str(cfg.get("audio_loop", "")).strip().lower() in ("1", "true", "yes", "on")
            result = str(transformer.composeImagesAudio(
                context, image_list, audio, output,
                int(cfg.get("width") or 512), int(cfg.get("height") or 512), int(cfg.get("fps") or 25),
                str(cfg.get("fit") or "contain"), str(cfg.get("background") or "#000000"),
                float(cfg.get("duration") or 0), float(cfg.get("image_duration") or 0), audio_loop))
            art = _jobs.register_file(result, graph_uid, nid, user_id, "video", "mp4")
            out = {"output": result, "format": "mp4", "bytes": os.path.getsize(result),
                   "artifact_id": art["artifact_id"], "images": len(images), "audio": bool(audio)}
            out["job_id"] = job["job_id"]
            _jobs.update_job(job["job_id"], status="succeeded", progress=100)
            return {"id": nid, "type": ntype, "ok": True, "result": out,
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
        except Exception as exc:
            _jobs.update_job(job["job_id"], status="failed", error=str(exc))
            return {"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300],
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
    if ntype in ("si.media.audio.load", "si.media.video.load", "si.media.video.thumbnail"):
        path = str(cfg.get("path") or "").strip()
        if not path:
            return {"id": nid, "type": ntype, "ok": False, "error": "media path required"}
        job = _jobs.create_job(graph_uid, nid, ntype, user_id)
        _jobs.update_job(job["job_id"], status="running", progress=5)
        try:
            from java import jclass
            media = jclass("com.sases.mobile.MediaInfo")
            if ntype == "si.media.video.thumbnail":
                output = str(cfg.get("output") or "").strip() or str(_artifacts / ("thumb_" + secrets.token_hex(8) + ".jpg"))
                result = str(media.thumbnail(path, float(cfg.get("time") or 1), int(cfg.get("width") or 0), output))
                art = _jobs.register_file(output, graph_uid, nid, user_id, "image", "jpeg")
                out = {"output": result, "format": "image", "artifact_id": art["artifact_id"]}
            else:
                out = json.loads(str(media.probe(path)))
            out["job_id"] = job["job_id"]
            _jobs.update_job(job["job_id"], status="succeeded", progress=100)
            return {"id": nid, "type": ntype, "ok": True, "result": out,
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
        except Exception as exc:
            _jobs.update_job(job["job_id"], status="failed", error=str(exc))
            return {"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300],
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
    if ntype in (
        "si.media.video.trim", "si.media.audio.trim", "si.media.video.transcode",
        "si.media.video.export", "si.media.video.extract_audio",
        "si.media.video.concat", "si.media.audio.concat",
        "si.media.video.mux_audio", "si.media.audio_to_video",
    ):
        path = str(cfg.get("path") or "").strip()
        audio_only = ntype in ("si.media.audio.trim", "si.media.audio.concat", "si.media.video.extract_audio")
        suffix = ".m4a" if audio_only else ".mp4"
        raw_out = str(cfg.get("output") or "").strip()
        output = raw_out or str(_artifacts / ("media_" + secrets.token_hex(8) + suffix))
        job = _jobs.create_job(graph_uid, nid, ntype, user_id)
        _jobs.update_job(job["job_id"], status="running", progress=5)
        try:
            from java import jclass
            context = jclass("android.app.ActivityThread").currentApplication()
            if context is None:
                raise RuntimeError("Android application context unavailable")
            transformer = jclass("com.sases.mobile.LocalMediaTransformer")
            if ntype in ("si.media.video.trim", "si.media.audio.trim"):
                if not path:
                    raise ValueError("media trim requires config.path")
                start = float(cfg.get("start") or 0)
                end = float(cfg.get("end") or 0)
                result = str(transformer.trim(context, path, start, end, audio_only, output))
            elif ntype in ("si.media.video.transcode", "si.media.video.export"):
                if not path:
                    raise ValueError("media transcode requires config.path")
                width = int(cfg.get("width") or 0)
                height = int(cfg.get("height") or 0)
                fps = int(cfg.get("fps") or 0)
                result = str(transformer.transcode(context, path, output, width, height, fps))
            elif ntype == "si.media.video.extract_audio":
                if not path:
                    raise ValueError("extract_audio requires config.path")
                result = str(transformer.extractAudio(context, path, output))
            elif ntype == "si.media.video.mux_audio":
                video = str(cfg.get("video") or "").strip()
                audio = str(cfg.get("audio") or "").strip()
                if not video or not audio:
                    raise ValueError("mux_audio requires config.video and config.audio")
                result = str(transformer.muxAudio(context, video, audio, output))
            elif ntype == "si.media.audio_to_video":
                if not path:
                    raise ValueError("audio_to_video requires config.path")
                result = str(transformer.audioToVideo(
                    context, path, output, int(cfg.get("width") or 512),
                    int(cfg.get("height") or 512), int(cfg.get("fps") or 25)))
            else:
                inputs = cfg.get("inputs") or []
                if not inputs:
                    inputs = [
                        ((r or {}).get("result") or {}).get("output") or ""
                        for r in _upstream(nid, edges, by_result)
                    ]
                inputs = [str(p) for p in inputs if str(p or "").strip()]
                if len(inputs) < 2:
                    raise ValueError("media concat requires at least two inputs")
                input_list = jclass("java.util.ArrayList")()
                for input_path in inputs:
                    input_list.add(input_path)
                result = str(transformer.concat(
                    context, input_list, bool(cfg.get("with_audio", False)), audio_only, output))
            fmt = "m4a" if audio_only else "mp4"
            art = _jobs.register_file(result, graph_uid, nid, user_id,
                                      "audio" if audio_only else "video", fmt)
            out = {"output": result, "format": fmt, "bytes": os.path.getsize(result),
                   "artifact_id": art["artifact_id"]}
            out["job_id"] = job["job_id"]
            _jobs.update_job(job["job_id"], status="succeeded", progress=100)
            return {"id": nid, "type": ntype, "ok": True, "result": out,
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
        except Exception as exc:
            _jobs.update_job(job["job_id"], status="failed", error=str(exc))
            return {"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300],
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
    if ntype.startswith("si.music."):
        local_cfg = dict(cfg)
        if ntype in ("si.music.synth", "si.music.render") and not local_cfg.get("output"):
            local_cfg["output"] = str(_artifacts / ("music_" + secrets.token_hex(8) + ".wav"))
        job = _jobs.create_job(graph_uid, nid, ntype, user_id)
        _jobs.update_job(job["job_id"], status="running", progress=5)
        try:
            out = _music.run_node(ntype, local_cfg, _upstream(nid, edges, by_result))
            if out.get("output"):
                art = _jobs.register_file(out.get("output") or "", graph_uid, nid, user_id, "audio",
                                          out.get("format") or "wav")
                out["artifact_id"] = art["artifact_id"]
            out["job_id"] = job["job_id"]
            _jobs.update_job(job["job_id"], status="succeeded", progress=100)
            return {"id": nid, "type": ntype, "ok": True, "result": out,
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
        except Exception as exc:
            _jobs.update_job(job["job_id"], status="failed", error=str(exc))
            return {"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300],
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
    if ntype == "si.capability.run":
        cap_id = str(cfg.get("capability_id") or "").strip()
        if not cap_id:
            raise ValueError("si.capability.run requires config.capability_id")
        cap_inputs = []
        for src in _upstream(nid, edges, by_result):
            res = (src or {}).get("result") if isinstance(src, dict) else None
            if not isinstance(res, dict):
                continue
            if res.get("artifact_id"):
                cap_inputs.append({"artifact_id": str(res["artifact_id"])})
            elif res.get("output") or res.get("path"):
                cap_inputs.append({"path": str(res.get("output") or res.get("path"))})
        if not cap_inputs and cfg.get("path"):
            cap_inputs.append({"path": str(cfg.get("path"))})
        cap_params = cfg.get("params") or {}
        if isinstance(cap_params, str):
            try:
                cap_params = json.loads(cap_params) if cap_params.strip() else {}
            except Exception:
                raise ValueError("capability params must be valid JSON")
        if not isinstance(cap_params, dict):
            cap_params = {}
        from core.services import capability_service as _capability
        out = _capability.run_capability(user_id, cap_id, cap_inputs, cap_params, graph_uid, nid)
        if not out.get("ok"):
            return {"id": nid, "type": ntype, "ok": False, "error": str(out.get("error") or "capability failed"),
                    "job_id": out.get("job_id") or "", "child_run_id": out.get("job_id") or ""}
        art = out.get("artifact") or {}
        result = {"output": out.get("output") or art.get("path") or "",
                  "artifact_id": art.get("artifact_id") or "",
                  "format": out.get("format") or "json",
                  "report": out.get("report") or {},
                  "capability_id": cap_id,
                  "capability_job_id": out.get("job_id") or "",
                  "artifacts": out.get("artifacts") or []}
        return {"id": nid, "type": ntype, "ok": True, "result": result,
                "job_id": out.get("job_id") or "", "child_run_id": out.get("job_id") or ""}
    if ntype.startswith("si.3d."):
        upstream = _upstream(nid, edges, by_result)
        job = _jobs.create_job(graph_uid, nid, ntype, user_id)
        _jobs.update_job(job["job_id"], status="running", progress=5)
        try:
            out = _geometry.run_node(ntype, cfg, upstream)
            if out.get("output"):
                art = _jobs.register_file(
                    out.get("output"), graph_uid, nid, user_id,
                    "video" if ntype == "si.3d.render" else "geometry",
                    out.get("format") or "",
                )
                out["artifact_id"] = art["artifact_id"]
            out["job_id"] = job["job_id"]
            _jobs.update_job(job["job_id"], status="succeeded", progress=100)
            return {"id": nid, "type": ntype, "ok": True, "result": out,
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
        except Exception as exc:
            _jobs.update_job(job["job_id"], status="failed", error=str(exc))
            return {"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300],
                    "job_id": job["job_id"], "child_run_id": job["job_id"]}
    raise ValueError("local runner currently supports si.3d.*, si.output and si.task only: " + ntype)


def _execute_run(graph_uid, run_id, user_id=0):
    from core.db import db_cursor
    status = "completed"
    rows = []
    try:
        g = _ngs.get_graph("local", graph_uid)
        if not g:
            raise ValueError("graph not found")
        order, nodes, edges = _order(g.get("graph") or {})
        by_result = {}
        for nid in order:
            row = _execute_node(graph_uid, nid, nodes[nid], edges, by_result, user_id)
            rows.append(row)
            by_result[nid] = row
            if not row.get("ok"):
                status = "partial"
            with db_cursor(commit=True) as cur:
                cur.execute(
                    "INSERT INTO node_graph_results(graph_uid,node_id,run_id,status,result_json,updated_at) "
                    "VALUES(?,?,?,?,?,?) ON CONFLICT(graph_uid,node_id) DO UPDATE SET "
                    "run_id=excluded.run_id,status=excluded.status,result_json=excluded.result_json,updated_at=excluded.updated_at",
                    (graph_uid, str(nid), run_id, "ok" if row.get("ok") else "failed",
                     json.dumps(row, ensure_ascii=False), _now()),
                )
    except Exception as exc:
        status = "failed"
        rows.append({"ok": False, "error": str(exc)[:300]})
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE node_graph_runs SET status=?,result_json=?,finished_at=? WHERE run_id=?",
            (status, json.dumps(rows, ensure_ascii=False), _now(), run_id),
        )


def start_run(graph_uid, user_id=0):
    from core.db import db_cursor
    g = _ngs.get_graph("local", graph_uid)
    if not g:
        return None
    run_id = "run_" + secrets.token_hex(8)
    now = _now()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO node_graph_runs(run_id,graph_uid,user_id,status,result_json,created_at,finished_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (run_id, graph_uid, int(user_id), "queued", "[]", now, ""),
        )
    threading.Thread(target=_execute_run, args=(graph_uid, run_id, int(user_id)), daemon=True).start()
    return {"run_id": run_id, "status": "queued", "created_at": now}


def list_results(graph_uid):
    from core.db import db_cursor
    with db_cursor() as cur:
        cur.execute("SELECT * FROM node_graph_results WHERE graph_uid=? ORDER BY id", (graph_uid,))
        return [dict(r) for r in cur.fetchall()]


def get_run(graph_uid, run_id):
    from core.db import db_cursor
    with db_cursor() as cur:
        cur.execute("SELECT * FROM node_graph_runs WHERE graph_uid=? AND run_id=?", (graph_uid, run_id))
        row = cur.fetchone()
        return dict(row) if row else None


def list_jobs(graph_uid):
    return _jobs.list_jobs(graph_uid)


def local_user_id():
    return _local_user


def local_profile():
    return _user_service.get_user_profile(_local_user)


def list_conversations():
    return _conversations.list_conversations(_local_user)


def create_conversation(title="本地会话"):
    return _conversations.create_conversation(_local_user, title=title or "本地会话")


def get_messages(conversation_id, limit=50, offset=0):
    return _conversations.get_messages(_local_user, int(conversation_id), int(limit), int(offset))


def add_message(conversation_id, sender, content, attachments=None):
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        conv = cur.execute(
            "SELECT id FROM conversations WHERE id=? AND user_id=?",
            (int(conversation_id), _local_user),
        ).fetchone()
        if not conv:
            return None
        cur.execute(
            "INSERT INTO messages(conversation_id,sender,content,attachments) VALUES(?,?,?,?)",
            (int(conversation_id), str(sender or "user"), str(content or ""),
             json.dumps(attachments or [], ensure_ascii=False)),
        )
        mid = cur.lastrowid
        cur.execute("UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (int(conversation_id),))
    return {"id": mid, "conversation_id": int(conversation_id), "sender": str(sender or "user"),
            "content": str(content or ""), "attachments": attachments or []}


def delete_conversation(conversation_id):
    return _conversations.delete_conversation(_local_user, int(conversation_id))


def _issue_auth(user_id, sases_id):
    token = _security.create_access_token(int(user_id))
    return {"access_token": token, "token": token, "user_id": int(user_id), "sases_id": sases_id or ""}


def register_user(username, password):
    username = str(username or "").strip()
    password = str(password or "")
    if not username or not password:
        return None
    uid = _auth.create_user(username, password)
    if not uid:
        return None
    user = _auth.get_user_by_id(uid) or {}
    return _issue_auth(uid, user.get("sases_id") or "")


def login_user(username, password):
    user = _auth.authenticate_user(str(username or "").strip(), str(password or ""))
    if not user:
        return None
    return _issue_auth(user["id"], user.get("sases_id") or "")


def _bind_hz(base_url, token):
    configure_remote_hz(base_url, token, True)
    try:
        from java import jclass
        context = jclass("android.app.ActivityThread").currentApplication()
        if context is not None:
            jclass("com.sases.mobile.LocalRuntime").bindHzAndStartBackground(
                context, base_url, token)
    except Exception:
        pass


def login_with_hub(username, password):
    """Authenticate against HZ, keep a local session and bind the HZ source."""
    from core.services import hub_auth_service
    return hub_auth_service.login_with_hub(username, password, on_identity=_bind_hz)


def register_with_hub(username, password, email=""):
    """Create the HZ account, then create/bind the local session."""
    from core.services import hub_auth_service
    return hub_auth_service.register_with_hub(
        username, password, email, on_identity=_bind_hz)


def reset_password_with_hub(username, email, new_password):
    from core.services import hub_auth_service
    return hub_auth_service.reset_password_with_hub(username, email, new_password)


def auth_from_token(token):
    if token in ("local", ""):
        return {"user": local_profile(), "user_id": _local_user}
    payload = _security.decode_token(token)
    if not payload:
        return None
    try:
        uid = int(payload.get("sub"))
    except Exception:
        return None
    user = _auth.get_user_by_id(uid)
    if not user:
        return None
    return {"user": user, "user_id": uid}


def list_agents():
    out = []
    for m in list_models():
        out.append({
            "agent_id": m.get("id"),
            "id": m.get("id"),
            "name": m.get("name") or m.get("model_name") or m.get("id"),
            "type": m.get("model_type"),
            "provider": m.get("provider") or "",
            "model_name": m.get("model_name") or "",
            "is_primary": bool(m.get("is_primary")),
            "is_virtual": False,
        })
    return out


def primary_agent():
    agents = list_agents()
    if not agents:
        return {"primary_agent_id": "", "primary_agent_name": "", "agent": None, "agent_id": ""}
    agent = next((a for a in agents if a.get("is_primary")), agents[0])
    return {"primary_agent_id": agent["agent_id"], "primary_agent_name": agent["name"],
            "agent": agent, "agent_id": agent["agent_id"]}


def list_models():
    from core.db import db_cursor
    with db_cursor() as cur:
        cur.execute(
            "SELECT id,name,provider,model_type,model_name,node_url,is_shared,visibility,price "
            "FROM model_configs WHERE user_id=? ORDER BY created_at DESC", (_local_user,)
        )
        rows = [dict(r) for r in cur.fetchall()]
        primary = ""
        try:
            row = cur.execute("SELECT primary_agent_id FROM user_settings WHERE user_id=?", (_local_user,)).fetchone()
            primary = str(row["primary_agent_id"] or "") if row else ""
        except Exception:
            primary = ""
    for row in rows:
        row["is_primary"] = str(row.get("id")) == primary
    return rows


def _set_primary(model_id):
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO user_settings(user_id,primary_agent_id) VALUES(?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET primary_agent_id=excluded.primary_agent_id",
            (_local_user, model_id),
        )


def save_local_model(node_url, model_name, name=""):
    from core.db import db_cursor
    node_url = str(node_url or "").strip().rstrip("/")
    model_name = str(model_name or "").strip()
    if not node_url or not model_name:
        return None
    mid = "local-model-" + secrets.token_hex(6)
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO model_configs(id,user_id,model_type,name,provider,api_key_encrypted,node_url,model_name) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (mid, _local_user, "local", name or model_name, "ollama", "", node_url, model_name),
        )
    _set_primary(mid)
    return {"id": mid, "name": name or model_name, "model_type": "local", "model_name": model_name,
            "node_url": node_url, "is_primary": True}


def save_api_model(provider, api_key, model_name="", name="", base_url=""):
    from core.db import db_cursor
    provider = str(provider or "").strip().lower()
    api_key = str(api_key or "").strip()
    if not provider or not api_key:
        return None
    mid = "api-model-" + secrets.token_hex(6)
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO model_configs(id,user_id,model_type,name,provider,api_key_encrypted,node_url,model_name) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (mid, _local_user, "api", name or provider, provider,
             _secure_encrypt(api_key), str(base_url or "").strip(), model_name or ""),
        )
    _set_primary(mid)
    return {"id": mid, "name": name or provider, "provider": provider, "model_type": "api",
            "model_name": model_name or "", "node_url": str(base_url or "").strip(), "is_primary": True}


def update_model(model_id, fields):
    from core.services import model_service
    ok = model_service.update_model(
        _local_user, model_id,
        name=fields.get("name"), provider=fields.get("provider"),
        api_key=fields.get("api_key"), node_url=fields.get("node_url"),
        model_name=fields.get("model_name"))
    if not ok:
        return None
    return {"status": "updated"}


def delete_model(model_id):
    from core.services import model_service
    result = model_service.delete_model(_local_user, model_id)
    if not result or not result.get("deleted"):
        return None
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        row = cur.execute("SELECT primary_agent_id FROM user_settings WHERE user_id=?", (_local_user,)).fetchone()
        if row and str(row["primary_agent_id"] or "") == str(model_id):
            nxt = cur.execute(
                "SELECT id FROM model_configs WHERE user_id=? ORDER BY created_at DESC LIMIT 1",
                (_local_user,),
            ).fetchone()
            if nxt:
                cur.execute("UPDATE user_settings SET primary_agent_id=? WHERE user_id=?", (nxt["id"], _local_user))
            else:
                cur.execute("UPDATE user_settings SET primary_agent_id='' WHERE user_id=?", (_local_user,))
    return {"status": "deleted"}


def update_model_share(model_id, fields):
    from core.db import db_cursor
    from core.services import model_service
    with db_cursor() as cur:
        row = cur.execute("SELECT id FROM model_configs WHERE id=? AND user_id=?", (model_id, _local_user)).fetchone()
    if not row:
        return None
    model_service.update_model_share(
        _local_user, model_id,
        int(fields.get("is_shared") or 0),
        str(fields.get("visibility") or "private"),
        float(fields.get("price") or 0),
    )
    return {"status": "updated"}


def get_model_refs(model_id):
    from core.services import model_service
    return model_service.get_model_refs(_local_user, model_id)


def test_model(model_id):
    import asyncio
    from core.db import db_cursor
    with db_cursor() as cur:
        row = cur.execute("SELECT * FROM model_configs WHERE id=? AND user_id=?", (model_id, _local_user)).fetchone()
    if not row:
        return None
    reply = asyncio.run(_chat.call_model_with_config(dict(row), "Reply with exactly: OK", user_id=_local_user))
    return {"ok": True, "reply": str(reply)[:300]}
def wisdom_nodes():
    return _wisdom.get_nodes(_local_user)


def _map_cache_table(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS wisdom_map_cache ("
        "id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )


def _store_map_cache(envelope):
    if not isinstance(envelope, dict):
        return
    payload = envelope.get("snapshot") if isinstance(envelope.get("snapshot"), dict) else envelope
    data = payload.get("map") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        _map_cache_table(cur)
        cur.execute(
            "INSERT INTO wisdom_map_cache(id,payload,updated_at) VALUES(1,?,?) "
            "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at",
            (json.dumps(data, ensure_ascii=False), _now()),
        )


def map_cache():
    from core.db import db_cursor
    with db_cursor() as cur:
        _map_cache_table(cur)
        row = cur.execute("SELECT payload FROM wisdom_map_cache WHERE id=1").fetchone()
    if not row:
        return {}
    try:
        data = json.loads(row["payload"])
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def import_wisdom_snapshot(envelope):
    result = _wisdom_snapshot.import_scene_snapshot(envelope, "local")
    _store_map_cache(envelope)
    return result


def receive_hive_event(event):
    if str(event.get("aggregate_type") or "") != "wisdom_snapshot":
        return {"ok": True, "ignored": True}
    payload = event.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("wisdom_snapshot event requires payload")
    result = import_wisdom_snapshot(payload)
    return {"ok": True, "imported": result}


def _wisdom_sync_row():
    from core.db import db_cursor
    with db_cursor() as cur:
        row = cur.execute("SELECT * FROM wisdom_sync_sources WHERE id=1").fetchone()
    return dict(row) if row else None


def _unregister_push_peer(source_url, token, owner, push_url):
    push_url = str(push_url or "").strip()
    if not push_url or not token:
        return {"ok": False, "skipped": True}
    parsed = urllib.parse.urlsplit(str(source_url or ""))
    base = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")
    if not base:
        return {"ok": False, "error": "desktop URL required"}
    body = json.dumps({"url": push_url, "owner_sases_id": str(owner or "")}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        base + "/wisdom-space/snapshot/peer/remove", data=body, method="POST",
        headers={"Content-Type": "application/json", "X-SASES-Wisdom-Sync-Token": str(token)},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def _remote_hz_table(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS remote_hz_sources (
            id INTEGER PRIMARY KEY CHECK(id=1),
            url TEXT NOT NULL DEFAULT '',
            token_encrypted TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            last_read_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT ''
        )
    """)


def _remote_hz_row():
    from core.db import db_cursor
    with db_cursor() as cur:
        _remote_hz_table(cur)
        row = cur.execute("SELECT * FROM remote_hz_sources WHERE id=1").fetchone()
    return dict(row) if row else None


def configure_remote_hz(url, token="", enabled=True):
    from core.db import db_cursor
    url = str(url or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ValueError("remote HZ url must start with http:// or https://")
    with db_cursor(commit=True) as cur:
        _remote_hz_table(cur)
        existing = cur.execute("SELECT * FROM remote_hz_sources WHERE id=1").fetchone()
        enc = _secure_encrypt(str(token)) if token else (existing["token_encrypted"] if existing else "")
        cur.execute(
            "INSERT INTO remote_hz_sources(id,url,token_encrypted,enabled,updated_at) VALUES(1,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET url=excluded.url,token_encrypted=excluded.token_encrypted,"
            "enabled=excluded.enabled,updated_at=excluded.updated_at,last_error=''",
            (url, enc, 1 if enabled else 0, _now()),
        )
    return remote_hz_status()


def remote_hz_status():
    row = _remote_hz_row()
    if not row:
        return {"configured": False, "enabled": False}
    return {
        "configured": bool(row.get("url")),
        "enabled": bool(row.get("enabled")),
        "url": row.get("url") or "",
        "token_present": bool(row.get("token_encrypted")),
        "last_error": row.get("last_error") or "",
        "last_read_at": row.get("last_read_at") or "",
    }


def clear_remote_hz():
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        _remote_hz_table(cur)
        cur.execute("DELETE FROM remote_hz_sources WHERE id=1")
    return {"configured": False, "enabled": False}


_REMOTE_HZ_ALLOWED = (
    "/yunchong/tasks",
    "/yunchong/refresh-info",
    "/base/facilities",
    "/pet/list",
    "/credits/balance",
    "/node-workspace/recommend",
    "/wisdom-space/snapshot/export",
    "/static/apk_version.json",
)


def remote_hz_allowed_paths():
    return list(_REMOTE_HZ_ALLOWED)


def _remote_hz_credit_cache_table(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS remote_hz_credit_cache ("
        "id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )


def _cache_remote_hz_credits(payload):
    if not isinstance(payload, dict):
        return
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        _remote_hz_credit_cache_table(cur)
        cur.execute(
            "INSERT INTO remote_hz_credit_cache(id,payload,updated_at) VALUES(1,?,?) "
            "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at",
            (json.dumps(payload, ensure_ascii=False), _now()),
        )


def cached_remote_hz_credits():
    from core.db import db_cursor
    with db_cursor() as cur:
        _remote_hz_credit_cache_table(cur)
        row = cur.execute("SELECT payload,updated_at FROM remote_hz_credit_cache WHERE id=1").fetchone()
    if not row:
        return None
    try:
        payload = json.loads(row["payload"])
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return {"payload": payload, "updated_at": row["updated_at"] or ""}


def remote_hz_read(path, query=""):
    """Fixed GET-only read path. Returns None when no read-only HZ source is active."""
    row = _remote_hz_row()
    if not row or not row.get("url") or not row.get("enabled"):
        return None
    if str(path or "") not in _REMOTE_HZ_ALLOWED:
        return None
    from core.db import db_cursor
    token = _secure_decrypt(row.get("token_encrypted") or "")
    url = str(row.get("url") or "").rstrip("/") + str(path)
    if query:
        url += "?" + str(query)
    headers = {"Accept": "application/json", "X-SASES-Read-Only": "1"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers, method="GET")
    status = 502
    error = ""
    data = None
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            status = int(getattr(response, "status", 200))
            raw = response.read().decode("utf-8", "replace")
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, (dict, list)):
            raise ValueError("remote HZ returned non-JSON object")
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        try:
            error = exc.read().decode("utf-8", "replace")[:500]
        except Exception:
            error = str(exc)
    except Exception as exc:
        error = str(exc)[:500]
    with db_cursor(commit=True) as cur:
        _remote_hz_table(cur)
        if error:
            cur.execute("UPDATE remote_hz_sources SET last_error=?,last_read_at=? WHERE id=1",
                        (error, _now()))
        else:
            cur.execute("UPDATE remote_hz_sources SET last_error='',last_read_at=? WHERE id=1",
                        (_now(),))
    if error:
        return {"ok": False, "status": status if status >= 400 else 502, "error": error}
    if path == "/credits/balance":
        _cache_remote_hz_credits(data)
    return {"ok": True, "status": status, "data": data}


_REMOTE_HZ_SNAPSHOT_LOCK = threading.Lock()


def _remote_hz_snapshot_state_table(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS remote_hz_snapshot_state ("
        "id INTEGER PRIMARY KEY CHECK(id=1),"
        "content_hash TEXT NOT NULL DEFAULT '',"
        "source_revision TEXT NOT NULL DEFAULT '',"
        "imported_at TEXT NOT NULL DEFAULT '',"
        "last_error TEXT NOT NULL DEFAULT '')"
    )


def _remote_hz_snapshot_state():
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        _remote_hz_snapshot_state_table(cur)
        row = cur.execute(
            "SELECT content_hash,source_revision,imported_at,last_error "
            "FROM remote_hz_snapshot_state WHERE id=1"
        ).fetchone()
    return dict(row) if row else {
        "content_hash": "", "source_revision": "", "imported_at": "", "last_error": "",
    }


def _set_remote_hz_snapshot_state(content_hash="", source_revision="", imported_at="", last_error=""):
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        _remote_hz_snapshot_state_table(cur)
        cur.execute(
            "INSERT INTO remote_hz_snapshot_state(id,content_hash,source_revision,imported_at,last_error) "
            "VALUES(1,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET content_hash=excluded.content_hash,"
            "source_revision=excluded.source_revision,"
            "imported_at=excluded.imported_at,last_error=excluded.last_error",
            (str(content_hash or ""), str(source_revision or ""), str(imported_at or ""),
             str(last_error or "")[:500]),
        )


def _record_remote_hz_snapshot_error(error):
    state = _remote_hz_snapshot_state()
    _set_remote_hz_snapshot_state(
        state.get("content_hash") or "", state.get("source_revision") or "",
        state.get("imported_at") or "", str(error or "")[:500]
    )


def _remote_hz_snapshot_content_hash(snapshot):
    """Hash stable scene data only; HZ's map projection changes every second."""
    if not isinstance(snapshot, dict):
        return ""
    core = {
        "graphs": snapshot.get("graphs") or [],
        "scene_objects": snapshot.get("scene_objects") or [],
        "node_assets": snapshot.get("node_assets") or [],
    }
    raw = json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _manual_wisdom_sync_active():
    try:
        row = _wisdom_sync_row()
    except Exception:
        return False
    return bool(row and row.get("enabled"))


def _local_wisdom_latest_update():
    from core.db import db_cursor
    latest = ""
    with db_cursor() as cur:
        for table in ("node_graphs", "scene_objects", "node_assets"):
            try:
                row = cur.execute(
                    "SELECT COALESCE(MAX(updated_at),'') AS t FROM %s WHERE owner_sases_id=?" % table,
                    ("local",),
                ).fetchone()
            except Exception:
                continue
            value = str(row["t"] or "") if row else ""
            if value > latest:
                latest = value
    return latest


def remote_hz_snapshot_sync_once():
    """Pull the user's signed HZ Wisdom snapshot into the local runtime."""
    row = _remote_hz_row()
    if not row or not row.get("url") or not row.get("enabled"):
        return {"ok": False, "error": "remote HZ not configured"}
    if _manual_wisdom_sync_active():
        return {"ok": False, "skipped": True, "reason": "manual wisdom sync active"}
    with _REMOTE_HZ_SNAPSHOT_LOCK:
        remote = remote_hz_read("/wisdom-space/snapshot/export")
        if not remote:
            return {"ok": False, "error": "remote HZ read unavailable"}
        if not remote.get("ok"):
            _record_remote_hz_snapshot_error(remote.get("error") or "remote HZ read failed")
            return {"ok": False, "status": remote.get("status"),
                    "error": remote.get("error") or "remote HZ read failed"}
        data = remote.get("data")
        snapshot = data.get("snapshot") if isinstance(data, dict) else None
        source_revision = str((snapshot or {}).get("revision") or "") if isinstance(snapshot, dict) else ""
        if not source_revision:
            _record_remote_hz_snapshot_error("snapshot revision missing")
            return {"ok": False, "error": "snapshot revision missing"}
        content_hash = _remote_hz_snapshot_content_hash(snapshot)
        if not content_hash:
            _record_remote_hz_snapshot_error("snapshot content missing")
            return {"ok": False, "error": "snapshot content missing"}
        state = _remote_hz_snapshot_state()
        if content_hash == str(state.get("content_hash") or ""):
            if state.get("last_error"):
                _set_remote_hz_snapshot_state(
                    content_hash, state.get("source_revision") or "",
                    state.get("imported_at") or "", ""
                )
            return {"ok": True, "unchanged": True, "content_hash": content_hash,
                    "source_revision": source_revision}
        imported_at = str(state.get("imported_at") or "")
        if imported_at and _local_wisdom_latest_update() > imported_at:
            _record_remote_hz_snapshot_error("local wisdom edits since the last import; remote update skipped")
            return {"ok": False, "conflict": True, "skipped": True,
                    "error": "local wisdom edits since the last import; remote update skipped"}
        try:
            imported = import_wisdom_snapshot(data)
        except Exception as exc:
            _record_remote_hz_snapshot_error(str(exc)[:500])
            return {"ok": False, "error": str(exc)[:500]}
        _set_remote_hz_snapshot_state(content_hash, source_revision, _now(), "")
        return {"ok": True, "imported": True, "content_hash": content_hash,
                "source_revision": source_revision, "result": imported}


# ---------------------------------------------------------------------------
# Wisdom per-entity bidirectional sync (graphs / scene_objects / node_assets)
# ---------------------------------------------------------------------------

_REMOTE_HZ_PUSH_PATH = "/wisdom-space/snapshot/push"
_REMOTE_HZ_PUSH_BATCH = 150
_SECRET_KEYS = {
    "api_key", "api_key_encrypted", "password", "password_hash", "secret",
    "token", "access_token", "refresh_token", "private_key", "ed25519_private_key",
    "jwt_secret",
}


def _remote_hz_entity_bases_table(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS remote_hz_entity_bases ("
        "collection TEXT NOT NULL,"
        "entity_id TEXT NOT NULL,"
        "base_hash TEXT NOT NULL DEFAULT '',"
        "remote_version INTEGER NOT NULL DEFAULT 0,"
        "conflict INTEGER NOT NULL DEFAULT 0,"
        "updated_at TEXT NOT NULL DEFAULT '',"
        "PRIMARY KEY (collection, entity_id))"
    )


def _remote_hz_entity_bases():
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        _remote_hz_entity_bases_table(cur)
        rows = cur.execute(
            "SELECT collection,entity_id,base_hash,remote_version,conflict,updated_at "
            "FROM remote_hz_entity_bases"
        ).fetchall()
    return {(str(r["collection"]), str(r["entity_id"])): dict(r) for r in rows}


def _set_remote_hz_entity_base(collection, entity_id, base_hash=None, remote_version=None,
                               conflict=None):
    """Upsert one entity base row. None keeps the existing value."""
    from core.db import db_cursor
    key = (str(collection), str(entity_id))
    with db_cursor(commit=True) as cur:
        _remote_hz_entity_bases_table(cur)
        row = cur.execute(
            "SELECT base_hash,remote_version,conflict FROM remote_hz_entity_bases "
            "WHERE collection=? AND entity_id=?", key
        ).fetchone()
        cur_base = str(row["base_hash"] or "") if row else ""
        cur_version = int(row["remote_version"] or 0) if row else 0
        cur_conflict = int(row["conflict"] or 0) if row else 0
        new_base = cur_base if base_hash is None else str(base_hash or "")
        new_version = cur_version if remote_version is None else int(remote_version or 0)
        new_conflict = cur_conflict if conflict is None else (1 if conflict else 0)
        cur.execute(
            "INSERT INTO remote_hz_entity_bases(collection,entity_id,base_hash,"
            "remote_version,conflict,updated_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(collection,entity_id) DO UPDATE SET base_hash=excluded.base_hash,"
            "remote_version=excluded.remote_version,conflict=excluded.conflict,"
            "updated_at=excluded.updated_at",
            (key[0], key[1], new_base, new_version, new_conflict, _now()),
        )


def _remote_hz_push(entities):
    """Fixed-path write entry. Only POST /wisdom-space/snapshot/push is allowed.

    Uses the decrypted HZ user JWT from remote_hz_sources (never the shared
    SASES_WISDOM_SYNC_TOKEN). The token is never logged.
    """
    row = _remote_hz_row()
    if not row or not row.get("url") or not row.get("enabled"):
        return {"ok": False, "error": "remote HZ not configured"}
    token = _secure_decrypt(row.get("token_encrypted") or "")
    if not token:
        return {"ok": False, "error": "remote HZ user token missing"}
    url = str(row.get("url") or "").rstrip("/") + _REMOTE_HZ_PUSH_PATH
    body = json.dumps(
        {"device_id": _remote_hz_device_id(), "entities": list(entities or [])},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": "Bearer " + token,
        },
    )
    status = 502
    error = ""
    data = None
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            status = int(getattr(response, "status", 200))
            raw = response.read().decode("utf-8", "replace")
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            raise ValueError("remote HZ push returned non-JSON object")
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        try:
            error = exc.read().decode("utf-8", "replace")[:500]
        except Exception:
            error = str(exc)
    except Exception as exc:
        error = str(exc)[:500]
    if error:
        return {"ok": False, "status": status if status >= 400 else 502, "error": error}
    return {"ok": True, "status": status, "data": data}


def _remote_hz_device_id():
    try:
        from core.node import identity
        from core.services import node_identity_service
        ident = node_identity_service.ensure_identity(Path(os.getcwd()))
        node_id = str(ident.get("node_id") or "")
        if node_id:
            return "mobile-" + node_id[:24]
    except Exception:
        pass
    return "mobile-local"


def _has_secret_field(value, path=""):
    """Mirror of HZ sync_service._has_secret: detect secret keys in config_json."""
    if isinstance(value, dict):
        for key, item in value.items():
            key_l = str(key).lower()
            if key_l in _SECRET_KEYS or "private_key" in key_l or key_l.endswith("_secret"):
                return path + "." + str(key) if path else str(key)
            found = _has_secret_field(item, (path + "." + str(key)).strip("."))
            if found:
                return found
    elif isinstance(value, list):
        for i, item in enumerate(value):
            found = _has_secret_field(item, f"{path}[{i}]")
            if found:
                return found
    return None


def _asset_config_has_secret(config_json):
    if config_json is None:
        return False
    if isinstance(config_json, str):
        text = config_json.strip()
        if not text:
            return False
        try:
            parsed = json.loads(text)
        except Exception:
            # Unparseable config: be conservative and refuse to send it.
            return True
    else:
        parsed = config_json
    return bool(_has_secret_field(parsed))


def _asset_pushable(asset):
    """Only private, unpublished, unlocked, non-official, secret-free local assets."""
    if not isinstance(asset, dict):
        return False
    if str(asset.get("owner_sases_id") or "") != "local":
        return False
    if str(asset.get("scope") or "user") == "official":
        return False
    if bool(asset.get("published")):
        return False
    if bool(asset.get("locked")):
        return False
    if str(asset.get("visibility") or "private") != "private":
        return False
    if _asset_config_has_secret(asset.get("config_json")):
        return False
    return True


def _remote_hz_entity_maps(snapshot):
    """Build {collection: {entity_id: (normalized_entity, hash)}} from HZ snapshot."""
    from core.services import wisdom_snapshot_service as wss
    maps = {"graphs": {}, "scene_objects": {}, "node_assets": {}}
    if not isinstance(snapshot, dict):
        return maps
    for item in snapshot.get("graphs") or []:
        if not isinstance(item, dict):
            continue
        uid = str(item.get("graph_uid") or "").strip()
        if not uid:
            continue
        norm = wss.normalize_graph_entity(item)
        maps["graphs"][uid] = (norm, wss.entity_hash("graphs", norm))
    for item in snapshot.get("scene_objects") or []:
        if not isinstance(item, dict):
            continue
        gid = str(item.get("graph_uid") or "").strip()
        nid = str(item.get("node_id") or "").strip()
        if not gid or not nid:
            continue
        norm = wss.normalize_scene_entity(item)
        maps["scene_objects"][gid + ":" + nid] = (norm, wss.entity_hash("scene_objects", norm))
    for item in snapshot.get("node_assets") or []:
        if not isinstance(item, dict):
            continue
        uid = str(item.get("node_uid") or "").strip()
        if not uid:
            continue
        norm = wss.normalize_asset_entity(item)
        maps["node_assets"][uid] = (norm, wss.entity_hash("node_assets", norm))
    return maps


def _local_entity_maps():
    """Build {collection: {entity_id: (payload, hash)}} from local owner 'local'."""
    from core.services import node_asset_store, node_graph_service, scene_object_service
    from core.services import wisdom_snapshot_service as wss
    maps = {"graphs": {}, "scene_objects": {}, "node_assets": {}}
    for row in node_graph_service.list_graphs("local"):
        uid = str(row.get("graph_uid") or "").strip()
        if not uid:
            continue
        raw_graph = row.get("graph") if isinstance(row.get("graph"), dict) else {}
        try:
            clean_graph = node_graph_service.validate_graph("local", raw_graph, uid, allow_empty=True)
        except Exception:
            continue
        entity = {
            "graph_uid": uid,
            "name": str(row.get("name") or ""),
            "description": str(row.get("description") or ""),
            "status": str(row.get("status") or "draft"),
            "graph": clean_graph,
        }
        norm = wss.normalize_graph_entity(entity)
        maps["graphs"][uid] = (norm, wss.entity_hash("graphs", norm))
    for row in scene_object_service.list_objects("local", include_unpublished=True):
        gid = str(row.get("graph_uid") or "").strip()
        nid = str(row.get("node_id") or "").strip()
        if not gid or not nid:
            continue
        entity = {
            "graph_uid": gid,
            "node_id": nid,
            "node_uid": str(row.get("node_uid") or ""),
            "layer_id": str(row.get("layer_id") or "default"),
            "x": row.get("x") or 0,
            "y": row.get("y") or 0,
            "z": row.get("z") or 0,
            "visible_in_wisdom": bool(row.get("visible_in_wisdom", True)),
            "visible_in_editor": bool(row.get("visible_in_editor", True)),
        }
        norm = wss.normalize_scene_entity(entity)
        maps["scene_objects"][gid + ":" + nid] = (norm, wss.entity_hash("scene_objects", norm))
    for row in node_asset_store.list_for("local"):
        uid = str(row.get("node_uid") or "").strip()
        if not uid:
            continue
        if str(row.get("owner_sases_id") or "") != "local":
            continue
        norm = wss.normalize_asset_entity(row)
        maps["node_assets"][uid] = (norm, wss.entity_hash("node_assets", norm))
    return maps


def _apply_remote_graph(entity):
    """Apply a remote graph entity to local owner 'local' (validated/cleaned)."""
    from core.db import db_cursor
    from core.services import node_graph_service, scene_object_service
    uid = str(entity.get("graph_uid") or "").strip()
    if not uid:
        return False
    graph = entity.get("graph") if isinstance(entity.get("graph"), dict) else {}
    try:
        clean = node_graph_service.validate_graph("local", graph, uid, allow_empty=True)
    except Exception:
        return False
    name = str(entity.get("name") or "")
    description = str(entity.get("description") or "")
    status = str(entity.get("status") or "draft")
    if status not in ("draft", "published"):
        status = "draft"
    graph_json = json.dumps(clean, ensure_ascii=False)
    now = _now()
    with db_cursor(commit=True) as cur:
        existing = cur.execute(
            "SELECT id,owner_sases_id FROM node_graphs WHERE graph_uid=?", (uid,)
        ).fetchone()
        if existing and str(existing["owner_sases_id"]) != "local":
            return False
        if existing:
            cur.execute(
                "UPDATE node_graphs SET name=?,description=?,status=?,graph_json=?,"
                "version=version+1,updated_at=? WHERE id=?",
                (name, description, status, graph_json, now, int(existing["id"])),
            )
        else:
            cur.execute(
                "INSERT INTO node_graphs(graph_uid,owner_sases_id,name,description,status,"
                "graph_json,version,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid, "local", name, description, status, graph_json, 1, now, now),
            )
    try:
        scene_object_service.sync_graph("local", uid, clean)
    except Exception:
        pass
    return True


def _apply_remote_scene(entity):
    from core.db import db_cursor
    from core.services import scene_object_service
    gid = str(entity.get("graph_uid") or "").strip()
    nid = str(entity.get("node_id") or "").strip()
    if not gid or not nid:
        return False
    scene_object_service.ensure_schema()
    now = _now()
    with db_cursor(commit=True) as cur:
        existing = cur.execute(
            "SELECT id FROM scene_objects WHERE owner_sases_id='local' AND graph_uid=? AND node_id=?",
            (gid, nid),
        ).fetchone()
        if existing:
            cur.execute(
                "UPDATE scene_objects SET node_uid=?,layer_id=?,x=?,y=?,z=?,"
                "visible_in_wisdom=?,visible_in_editor=?,updated_at=? WHERE id=?",
                (str(entity.get("node_uid") or ""), str(entity.get("layer_id") or "default"),
                 float(entity.get("x") or 0), float(entity.get("y") or 0),
                 float(entity.get("z") or 0),
                 1 if entity.get("visible_in_wisdom", True) else 0,
                 1 if entity.get("visible_in_editor", True) else 0,
                 now, int(existing["id"])),
            )
        else:
            cur.execute(
                "INSERT INTO scene_objects(owner_sases_id,graph_uid,node_id,node_uid,layer_id,"
                "x,y,z,visible_in_wisdom,visible_in_editor,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                ("local", gid, nid, str(entity.get("node_uid") or ""),
                 str(entity.get("layer_id") or "default"),
                 float(entity.get("x") or 0), float(entity.get("y") or 0),
                 float(entity.get("z") or 0),
                 1 if entity.get("visible_in_wisdom", True) else 0,
                 1 if entity.get("visible_in_editor", True) else 0, now, now),
            )
    return True


def _apply_remote_asset(entity):
    """Apply a remote asset to local owner 'local' (official/published/locked protected)."""
    from core.services import node_asset_store
    uid = str(entity.get("node_uid") or "").strip()
    if not uid:
        return False
    if str(entity.get("scope") or "user") == "official":
        return False
    if bool(entity.get("published")) or bool(entity.get("locked")):
        return False
    existing = node_asset_store.get(uid)
    if existing:
        if str(existing.get("owner_sases_id") or "") != "local":
            return False
        if bool(existing.get("published")) or bool(existing.get("locked")):
            return False
        if str(existing.get("scope") or "user") == "official":
            return False
    row = dict(entity)
    row["owner_sases_id"] = "local"
    row["published"] = False
    row["locked"] = False
    node_asset_store.upsert(row)
    return True


def _apply_remote_entity(collection, entity):
    if collection == "graphs":
        return _apply_remote_graph(entity)
    if collection == "scene_objects":
        return _apply_remote_scene(entity)
    if collection == "node_assets":
        return _apply_remote_asset(entity)
    return False


def _remote_hz_entity_sync_once():
    """Per-entity pull-merge-push against HZ. Never overwrites local or remote data."""
    row = _remote_hz_row()
    if not row or not row.get("url") or not row.get("enabled"):
        return {"ok": False, "error": "remote HZ not configured"}
    if _manual_wisdom_sync_active():
        return {"ok": False, "skipped": True, "reason": "manual wisdom sync active"}
    with _REMOTE_HZ_SNAPSHOT_LOCK:
        remote = remote_hz_read("/wisdom-space/snapshot/export")
        if not remote:
            return {"ok": False, "error": "remote HZ read unavailable"}
        if not remote.get("ok"):
            _record_remote_hz_snapshot_error(remote.get("error") or "remote HZ read failed")
            return {"ok": False, "status": remote.get("status"),
                    "error": remote.get("error") or "remote HZ read failed"}
        data = remote.get("data")
        snapshot = data.get("snapshot") if isinstance(data, dict) else None
        if not isinstance(snapshot, dict):
            _record_remote_hz_snapshot_error("snapshot content missing")
            return {"ok": False, "error": "snapshot content missing"}
        # Keep the map / credits / pet projection cache fresh.
        try:
            _store_map_cache(data)
        except Exception:
            pass
        remote_maps = _remote_hz_entity_maps(snapshot)
        local_maps = _local_entity_maps()
        bases = _remote_hz_entity_bases()
        stats = {"applied_remote": 0, "conflicts": 0, "pushed": 0, "pushed_ok": 0,
                 "pushed_conflict": 0, "errors": 0}

        # ---- Phase 1: merge remote entities into local (per entity) ----
        for collection in ("graphs", "scene_objects", "node_assets"):
            for entity_id, (entity, remote_hash) in remote_maps[collection].items():
                key = (collection, entity_id)
                base = bases.get(key)
                base_hash = str(base.get("base_hash") or "") if base else ""
                local_entry = local_maps[collection].get(entity_id)
                local_hash = local_entry[1] if local_entry else ""
                if not base_hash:
                    if not local_entry:
                        if _apply_remote_entity(collection, entity):
                            _set_remote_hz_entity_base(collection, entity_id,
                                                       base_hash=remote_hash, conflict=0)
                            stats["applied_remote"] += 1
                        else:
                            # official / protected asset: record base, do not import
                            _set_remote_hz_entity_base(collection, entity_id,
                                                       base_hash=remote_hash, conflict=0)
                    elif local_hash == remote_hash:
                        _set_remote_hz_entity_base(collection, entity_id,
                                                   base_hash=remote_hash, conflict=0)
                    else:
                        _set_remote_hz_entity_base(collection, entity_id, conflict=1)
                        stats["conflicts"] += 1
                    continue
                if remote_hash == base_hash:
                    continue
                if local_entry and local_hash == base_hash:
                    if _apply_remote_entity(collection, entity):
                        _set_remote_hz_entity_base(collection, entity_id,
                                                   base_hash=remote_hash, conflict=0)
                        stats["applied_remote"] += 1
                    else:
                        _set_remote_hz_entity_base(collection, entity_id, conflict=1)
                        stats["conflicts"] += 1
                elif not local_entry:
                    # local missing but base exists: suspected local delete; do not revive
                    _set_remote_hz_entity_base(collection, entity_id, conflict=1)
                    stats["conflicts"] += 1
                else:
                    # both sides changed
                    _set_remote_hz_entity_base(collection, entity_id, conflict=1)
                    stats["conflicts"] += 1

# ---- Phase 2: push local changes ----
# ---- Phase 2: push local changes ----
        # Re-read local state after Phase 1 merges so remote-applied entities are
        # not pushed back to HZ with stale pre-merge content.
        local_maps = _local_entity_maps()
        bases = _remote_hz_entity_bases()
        pending = []
        for collection in ("graphs", "scene_objects", "node_assets"):
            for entity_id, (payload, local_hash) in local_maps[collection].items():
                if collection == "node_assets" and not _asset_pushable(payload):
                    continue
                key = (collection, entity_id)
                base = bases.get(key)
                base_hash = str(base.get("base_hash") or "") if base else ""
                remote_entry = remote_maps[collection].get(entity_id)
                remote_hash = remote_entry[1] if remote_entry else ""
                if not base_hash:
                    if not remote_entry:
                        pending.append({"collection": collection, "entity_id": entity_id,
                                        "base_hash": "", "payload": payload})
                    elif local_hash == remote_hash:
                        _set_remote_hz_entity_base(collection, entity_id,
                                                   base_hash=remote_hash, conflict=0)
                    else:
                        _set_remote_hz_entity_base(collection, entity_id, conflict=1)
                        stats["conflicts"] += 1
                    continue
                if local_hash == base_hash:
                    continue
                if remote_hash and remote_hash != base_hash and remote_hash != local_hash:
                    _set_remote_hz_entity_base(collection, entity_id, conflict=1)
                    stats["conflicts"] += 1
                    continue
                pending.append({"collection": collection, "entity_id": entity_id,
                                "base_hash": base_hash, "payload": payload})

        for start in range(0, len(pending), _REMOTE_HZ_PUSH_BATCH):
            batch = pending[start:start + _REMOTE_HZ_PUSH_BATCH]
            stats["pushed"] += len(batch)
            result = _remote_hz_push(batch)
            if not result.get("ok"):
                stats["errors"] += 1
                _record_remote_hz_snapshot_error(result.get("error") or "remote HZ push failed")
                continue
            results = (result.get("data") or {}).get("results") or []
            by_key = {}
            for item in results:
                if isinstance(item, dict):
                    by_key[(str(item.get("collection") or ""),
                            str(item.get("entity_id") or ""))] = item
            for sent in batch:
                key = (sent["collection"], sent["entity_id"])
                res = by_key.get(key)
                if not res:
                    stats["errors"] += 1
                    continue
                status = str(res.get("status") or "")
                if status in ("applied", "unchanged"):
                    _set_remote_hz_entity_base(
                        key[0], key[1],
                        base_hash=str(res.get("current_hash") or ""),
                        remote_version=int(res.get("version") or 0),
                        conflict=0,
                    )
                    stats["pushed_ok"] += 1
                elif status == "skipped":
                    # skipped official/protected asset is not a real conflict
                    _set_remote_hz_entity_base(key[0], key[1], conflict=0)
                else:
                    _set_remote_hz_entity_base(key[0], key[1], conflict=1)
                    stats["pushed_conflict"] += 1

        _set_remote_hz_snapshot_state(
            _remote_hz_snapshot_content_hash(snapshot),
            str(snapshot.get("revision") or ""), _now(), "",
        )
        return {"ok": True, "stats": stats}


def _remote_hz_snapshot_sync_loop():
    # Give the Java side a moment to bind the HZ login before the first pull.
    time.sleep(5)
    while True:
        try:
            if _remote_hz_row():
                _remote_hz_entity_sync_once()
        except Exception:
            pass
        time.sleep(60)


def start_remote_hz_snapshot_sync_loop():
    global _remote_hz_snapshot_sync_started
    if _remote_hz_snapshot_sync_started:
        return
    _remote_hz_snapshot_sync_started = True
    threading.Thread(target=_remote_hz_snapshot_sync_loop, daemon=True).start()
    try:
        start_message_hub_sync_loop()
    except Exception:
        pass


def _remote_hz_credit_sync_loop():
    while True:
        try:
            if _remote_hz_row():
                remote_hz_read("/credits/balance")
        except Exception:
            pass
        time.sleep(60)


def _remote_hz_model_sync_loop():
    while True:
        try:
            row = _remote_hz_row()
            if row and row.get("url") and row.get("enabled"):
                token = _secure_decrypt(row.get("token_encrypted") or "")
                if token:
                    from core.services import account_model_sync
                    account_model_sync.sync_account_models(_local_user, token, str(row.get("url")))
        except Exception:
            pass
        time.sleep(60)


def start_remote_hz_model_sync_loop():
    """Keep account API model configs in sync with HZ while the app is alive."""
    global _remote_hz_model_sync_started
    if _remote_hz_model_sync_started:
        return
    _remote_hz_model_sync_started = True
    threading.Thread(target=_remote_hz_model_sync_loop, daemon=True).start()


def start_remote_hz_credit_sync_loop():
    """Keep the HZ credit cache current while the local app process is alive."""
    global _remote_hz_credit_sync_started
    if _remote_hz_credit_sync_started:
        return
    _remote_hz_credit_sync_started = True
    threading.Thread(target=_remote_hz_credit_sync_loop, daemon=True).start()


def _register_push_peer(source_url, token, owner, push_url):
    push_url = str(push_url or "").strip()
    if not push_url:
        return {"ok": False, "skipped": True}
    parsed = urllib.parse.urlsplit(str(source_url or ""))
    base = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")
    if not base or not token:
        return {"ok": False, "error": "desktop URL/token required for push registration"}
    body = json.dumps({"url": push_url, "owner_sases_id": str(owner or "")}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        base + "/wisdom-space/snapshot/peer", data=body, method="POST",
        headers={"Content-Type": "application/json", "X-SASES-Wisdom-Sync-Token": str(token)},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def configure_wisdom_sync(url, token="", owner="", interval_seconds=30, enabled=True, push_url=""):
    from core.db import db_cursor
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("sync url must start with http:// or https://")
    interval = max(5, min(3600, int(interval_seconds or 30)))
    owner = str(owner or "").strip()
    push_url = str(push_url or "").strip()
    with db_cursor(commit=True) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS wisdom_sync_sources (
                id INTEGER PRIMARY KEY CHECK(id=1),
                url TEXT NOT NULL,
                token_encrypted TEXT NOT NULL DEFAULT '',
                owner_sases_id TEXT NOT NULL DEFAULT '',
                push_url TEXT NOT NULL DEFAULT '',
                interval_seconds INTEGER NOT NULL DEFAULT 30,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_sync_at TEXT NOT NULL DEFAULT '',
                last_status TEXT NOT NULL DEFAULT '',
                last_error TEXT NOT NULL DEFAULT '',
                last_result TEXT NOT NULL DEFAULT '',
                last_revision TEXT NOT NULL DEFAULT '',
                last_event_cursor TEXT NOT NULL DEFAULT ''
            )
        """)
        try:
            cur.execute("ALTER TABLE wisdom_sync_sources ADD COLUMN last_revision TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE wisdom_sync_sources ADD COLUMN last_event_cursor TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE wisdom_sync_sources ADD COLUMN push_url TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass
        existing = cur.execute("SELECT * FROM wisdom_sync_sources WHERE id=1").fetchone()
        enc = _secure_encrypt(str(token)) if token else (existing["token_encrypted"] if existing else "")
        if not owner and existing:
            owner = str(existing["owner_sases_id"] or "")
        if not push_url and existing:
            push_url = str(existing["push_url"] or "")
        cur.execute(
            "INSERT INTO wisdom_sync_sources(id,url,token_encrypted,owner_sases_id,push_url,interval_seconds,enabled) "
            "VALUES(1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET url=excluded.url,"
            "token_encrypted=excluded.token_encrypted,owner_sases_id=excluded.owner_sases_id,"
            "push_url=excluded.push_url,interval_seconds=excluded.interval_seconds,enabled=excluded.enabled",
            (url, enc, owner, push_url, interval, 1 if enabled else 0),
        )
    start_wisdom_sync_loop()
    threading.Thread(target=wisdom_sync_run, daemon=True).start()
    status = wisdom_sync_status()
    registration_token = token or _secure_decrypt(enc)
    if enabled and push_url:
        status["push_registration"] = _register_push_peer(url, registration_token, owner, push_url)
    elif not enabled and push_url:
        status["push_unregistration"] = _unregister_push_peer(url, registration_token, owner, push_url)
    return status


def wisdom_sync_status():
    row = _wisdom_sync_row()
    if not row:
        return {"configured": False, "enabled": False}
    result = row.get("last_result") or ""
    try:
        parsed = json.loads(result) if result else None
    except Exception:
        parsed = None
    return {
        "configured": True,
        "url": row.get("url") or "",
        "owner_sases_id": row.get("owner_sases_id") or "",
        "push_url": row.get("push_url") or "",
        "interval_seconds": int(row.get("interval_seconds") or 30),
        "enabled": bool(row.get("enabled")),
        "token_present": bool(row.get("token_encrypted")),
        "last_sync_at": row.get("last_sync_at") or "",
        "last_status": row.get("last_status") or "",
        "last_error": row.get("last_error") or "",
        "last_result": parsed,
        "last_revision": row.get("last_revision") or "",
        "last_event_cursor": row.get("last_event_cursor") or "",
    }


def wisdom_sync_run():
    from core.db import db_cursor
    row = _wisdom_sync_row()
    if not row or not row.get("enabled"):
        return {"ok": False, "error": "no enabled sync source"}
    url = str(row.get("url") or "").strip()
    owner = str(row.get("owner_sases_id") or "").strip()
    event_mode = "/snapshot/events" in urllib.parse.urlsplit(url).path
    last_event_cursor = str(row.get("last_event_cursor") or "")
    if owner:
        parsed = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if not any(k == "owner" for k, _ in query):
            query.append(("owner", owner))
        if not any(k == "wait_seconds" for k, _ in query):
            query.append(("wait_seconds", str(max(5, min(25, int(row.get("interval_seconds") or 30))))))
        if event_mode and last_event_cursor and not any(k == "after" for k, _ in query):
            query.append(("after", last_event_cursor))
        url = urllib.parse.urlunsplit((
            parsed.scheme, parsed.netloc, parsed.path,
            urllib.parse.urlencode(query), parsed.fragment,
        ))
    headers = {"Accept": "application/json"}
    last_revision = str(row.get("last_revision") or "")
    if last_revision:
        headers["If-None-Match"] = last_revision
    token = ""
    try:
        token = _secure_decrypt(row.get("token_encrypted") or "") if row.get("token_encrypted") else ""
    except Exception:
        token = ""
    if token:
        headers["X-SASES-Wisdom-Sync-Token"] = token
    last_status = "error"
    last_error = ""
    result = None
    new_revision = last_revision
    new_event_cursor = last_event_cursor
    try:
        request = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read(4_000_000)
        data = json.loads(raw.decode("utf-8"))
        if isinstance(data, dict) and "events" in data:
            events = data.get("events") or []
            if not events:
                last_status = "not_modified"
                result = {"unchanged": True}
            else:
                latest = events[-1]
                envelope = latest.get("payload") or {}
                result = import_wisdom_snapshot(envelope)
                new_revision = str((envelope.get("snapshot") or {}).get("revision") or last_revision)
                new_event_cursor = str(latest.get("cursor") or last_event_cursor)
                last_status = "ok"
        else:
            result = import_wisdom_snapshot(data)
            new_revision = str((data.get("snapshot") or {}).get("revision") or last_revision)
            last_status = "ok"
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            last_status = "not_modified"
            result = {"unchanged": True}
        else:
            last_error = str(exc)[:500]
    except Exception as exc:
        last_error = str(exc)[:500]
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    persisted = json.dumps(result, ensure_ascii=False) if result else (row.get("last_result") or "")
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE wisdom_sync_sources SET last_sync_at=?,last_status=?,last_error=?,last_result=?,"
            "last_revision=?,last_event_cursor=? WHERE id=1",
            (now, last_status, last_error, persisted, new_revision, new_event_cursor),
        )
    return {"ok": last_status in ("ok", "not_modified"), "status": last_status,
            "unchanged": last_status == "not_modified", "error": last_error, "result": result}


def reset_wisdom_trust():
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS wisdom_sync_trust ("
            "node_id TEXT PRIMARY KEY, public_key TEXT NOT NULL, "
            "first_seen TEXT NOT NULL, last_seen TEXT NOT NULL)"
        )
        cur.execute("DELETE FROM wisdom_sync_trust")
    return {"ok": True, "trusted": []}


def clear_wisdom_sync_source():
    from core.db import db_cursor
    row = _wisdom_sync_row()
    unregistration = None
    if row and row.get("push_url"):
        unregistration = _unregister_push_peer(
            row.get("url") or "", _secure_decrypt(row.get("token_encrypted") or ""),
            row.get("owner_sases_id") or "", row.get("push_url") or "",
        )
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM wisdom_sync_sources WHERE id=1")
    return {"ok": True, "configured": False, "enabled": False,
            "push_unregistration": unregistration}


def _wisdom_sync_loop():
    last_run = 0.0
    while True:
        try:
            row = _wisdom_sync_row()
            if row and row.get("enabled"):
                interval = max(5, int(row.get("interval_seconds") or 30))
                if time.time() - last_run >= interval:
                    last_run = time.time()
                    wisdom_sync_run()
        except Exception:
            pass
        time.sleep(5)


def start_wisdom_sync_loop():
    global _wisdom_sync_thread_started
    if _wisdom_sync_thread_started:
        return
    _wisdom_sync_thread_started = True
    threading.Thread(target=_wisdom_sync_loop, daemon=True).start()


def _content_poll_loop():
    """Serve published local nodes to directory content requests."""
    from core import wisdom_directory_client
    while True:
        try:
            if wisdom_directory_client.hub_url():
                for request in wisdom_directory_client.poll_content_requests("local"):
                    request_id = str(request.get("id") or "")
                    try:
                        result = _workspace.read_content(
                            str(request.get("caller_sases_id") or ""),
                            str(request.get("node_uid") or ""),
                            allow_directory=False,
                        )
                        wisdom_directory_client.report_content(request_id, result=result)
                    except Exception as exc:
                        wisdom_directory_client.report_content(
                            request_id, error=(type(exc).__name__ + ": " + str(exc))[:500]
                        )
        except Exception:
            pass
        time.sleep(3)


def start_content_poll_loop():
    global _content_poll_started
    if _content_poll_started:
        return
    _content_poll_started = True
    threading.Thread(target=_content_poll_loop, daemon=True).start()


def publish_graph(graph_uid, body=None):
    g = _ngs.get_graph("local", graph_uid)
    if not g:
        return None
    body = body or {}
    return _workspace.publish_graph(
        "local", graph_uid, g.get("graph") or {}, g.get("name") or "",
        int(g.get("version") or 1), body.get("visibility") or "public",
        body.get("allowed_callers") or [],
        body.get("node_kind") or "user", body.get("stake_credits") or 0.0,
        body.get("price") or 0.0,
    )


def unpublish_graph(graph_uid):
    return _workspace.unpublish_graph("local", graph_uid)


def workspace_info():
    return _workspace.info("local")


def list_node_manifests():
    return _workspace.list_manifests("local")


def recommend_nodes(limit=20):
    return _workspace.recommend("local", int(limit or 20))


def get_node_manifest(node_uid):
    return _workspace.get_manifest(node_uid)


def get_node_content(node_uid):
    return _workspace.read_content("local", node_uid)


def verify_media_token(token, node_uid, media_id):
    return _workspace.verify_media_token(token, node_uid, media_id)


def resolve_media(node_uid, media_id, reader_sases_id=""):
    return _workspace.resolve_media(node_uid, media_id, reader_sases_id)


def get_artifact(artifact_id):
    try:
        return _jobs.get_artifact(artifact_id)
    except Exception:
        return None


def list_node_reviews(status="pending"):
    return _workspace.list_reviews(status)


def review_node(node_uid, action, note=""):
    return _workspace.review_node(node_uid, action, "local", note or "")


def get_node_availability(node_uid):
    return _workspace.availability(node_uid)


def _hz_chat_agent(token):
    """Pick an actual HZ agent; HZ primary may be empty for older accounts."""
    try:
        primary = _message_hub_request("GET", "/agents/primary", token)
        if primary.get("ok"):
            pid = str(((primary.get("data") or {}).get("primary_agent_id")) or "")
            if pid:
                return pid
        listing = _message_hub_request("GET", "/agents/list", token)
        if listing.get("ok"):
            agents = ((listing.get("data") or {}).get("agents") or [])
            for a in agents:
                if isinstance(a, dict) and str(a.get("type") or "") == "api" and not a.get("is_virtual"):
                    return str(a.get("agent_id") or "")
            for a in agents:
                if isinstance(a, dict) and str(a.get("type") or "") == "api":
                    return str(a.get("agent_id") or "")
    except Exception:
        pass
    return "sases_assistant_48"


def _hz_conversation_for(local_cid, token):
    from core.db import db_cursor
    # message_hub tables may be created lazily by the sync loop.
    with db_cursor() as cur:
        _message_hub_tables(cur)
        row = cur.execute(
            "SELECT hz_conversation_id FROM message_hub_conversation_links "
            "WHERE local_conversation_id=?",
            (int(local_cid),),
        ).fetchone()
    if row and row["hz_conversation_id"]:
        return int(row["hz_conversation_id"])
    # Let the existing hub sync create/map the conversation when possible.
    try:
        message_hub_sync_once()
    except Exception:
        pass
    with db_cursor() as cur:
        _message_hub_tables(cur)
        row = cur.execute(
            "SELECT hz_conversation_id FROM message_hub_conversation_links "
            "WHERE local_conversation_id=?",
            (int(local_cid),),
        ).fetchone()
    if row and row["hz_conversation_id"]:
        return int(row["hz_conversation_id"])
    # Last resort: create the HZ conversation and persist the link.
    agent = _hz_chat_agent(token)
    title = ""
    with db_cursor() as cur:
        cr = cur.execute("SELECT title FROM conversations WHERE id=?", (int(local_cid),)).fetchone()
        title = str((cr["title"] if cr else "") or "本地会话")
    created = _message_hub_request(
        "POST", "/messages/conversations", token,
        body={"agent_id": agent, "title": title},
    )
    if not created.get("ok"):
        raise ValueError("HZ conversation create failed: " + str(created.get("error") or "")[:200])
    cid = int(((created.get("data") or {}).get("conversation_id")) or 0)
    if not cid:
        raise ValueError("HZ conversation id missing")
    with db_cursor(commit=True) as cur:
        _message_hub_tables(cur)
        cur.execute(
            "INSERT INTO message_hub_conversation_links"
            "(local_conversation_id,hz_conversation_id,client_uid,updated_at) "
            "VALUES(?,?,?,?) ON CONFLICT(local_conversation_id) DO UPDATE SET "
            "hz_conversation_id=excluded.hz_conversation_id,updated_at=excluded.updated_at",
            (int(local_cid), cid, "mobile:local:%d" % int(local_cid), _now()),
        )
    return cid


def _hz_chat_reply(local_cid, content, attachments=None):
    base, token = _message_hub_source()
    if not base or not token:
        return None
    hz_cid = _hz_conversation_for(local_cid, token)
    agent = _hz_chat_agent(token)
    result = _message_hub_request(
        "POST", "/messages/send", token,
        body={"conversation_id": int(hz_cid), "agent_id": agent,
              "content": str(content or ""), "attachments": attachments or []},
    )
    if not result.get("ok"):
        raise ValueError("HZ agent 调用失败：" + str(result.get("error") or "")[:300])
    data = result.get("data") or {}
    reply = str(data.get("assistant_reply") or "")
    if not reply:
        raise ValueError("HZ agent 未返回文本")
    # Pull HZ user/assistant messages into the local conversation.
    try:
        message_hub_sync_once()
    except Exception:
        pass
    return {"conversation_id": int(local_cid), "assistant_reply": reply,
            "mode": "hz_agent", "model_called": True,
            "hz_conversation_id": int(hz_cid), "run_id": data.get("run_id")}


def hz_stream_chat(local_cid, content, attachments=None):
    """Open the HZ SSE stream for a local conversation (caller relays bytes)."""
    base, token = _message_hub_source()
    if not base or not token:
        return None
    hz_cid = _hz_conversation_for(local_cid, token)
    agent = _hz_chat_agent(token)
    payload = {
        "conversation_id": int(hz_cid),
        "agent_id": agent,
        "content": str(content or ""),
        "attachments": attachments or [],
    }
    request = urllib.request.Request(
        base + "/messages/stream",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                 "Accept": "text/event-stream"},
        method="POST",
    )
    return urllib.request.urlopen(request, timeout=600)


def chat_reply(conversation_id, content, agent_id="", create_if_missing=True, attachments=None):
    cid = int(conversation_id) if conversation_id else 0
    if not cid:
        if not create_if_missing:
            return None
        cid = int(_conversations.create_conversation(_local_user, title="本地会话"))
    if get_messages(cid, 1, 0) is None:
        return None
    # HZ-bound phone chat uses the HZ full agent. Local one-shot chat remains
    # the offline fallback only.
    try:
        if _message_hub_source()[0]:
            return _hz_chat_reply(cid, content, attachments=attachments)
    except Exception as exc:
        err = "模型调用失败：" + str(exc)[:400]
        try:
            add_message(cid, "assistant", err)
        except Exception:
            pass
        return {"conversation_id": cid, "assistant_reply": err,
                "mode": "hz_error", "model_called": False}
    add_message(cid, "user", content, attachments or [])
    if str(os.environ.get("SASES_MOBILE_AGENT_LOOP", "1")).strip().lower() in ("1", "true", "yes"):
        try:
            from core.services import agent_loop
            _agent_goal = content
            if attachments:
                try:
                    from core.services.mobile_attachments import attachments_ai_context
                    _att_ctx = attachments_ai_context(attachments)
                    if _att_ctx:
                        _agent_goal = str(content or "") + "\n\n" + _att_ctx
                except Exception:
                    pass
            _budget = int(os.environ.get("SASES_MOBILE_AGENT_BUDGET", "200000") or 200000)
            _run_id = _create_local_chat_run(cid, _agent_goal, _budget)
            _result = asyncio.run(agent_loop.run(
                _local_user, cid, _agent_goal,
                max_steps=int(os.environ.get("SASES_MOBILE_AGENT_STEPS", "16") or 16),
                budget_tokens=_budget,
                run_id=_run_id,
                multi_agent=False,
            ))
            _status = str((_result or {}).get("status") or "")
            if _status == "awaiting_user" and (_result or {}).get("question_id"):
                _qid = int(_result.get("question_id"))
                _q = {}
                try:
                    from core.services import agent_question_service
                    _q = agent_question_service.get(_qid) or {}
                except Exception:
                    _q = {}
                return {"conversation_id": cid, "assistant_reply": "",
                        "mode": "offline_agent_loop", "agent_status": "awaiting_user",
                        "awaiting_user": True, "question_id": _qid, "run_id": _run_id,
                        "question": str(_result.get("question") or _q.get("question") or ""),
                        "options": _q.get("options") or [],
                        "allow_input": bool(_q.get("allow_input", True)),
                        "multi_select": bool(_q.get("multi_select", False)),
                        "questions": _q.get("questions") or [],
                        "model_called": True}
            _reply = str((_result or {}).get("content") or "").strip()
            if _reply:
                add_message(cid, "assistant", _reply)
                return {"conversation_id": cid, "assistant_reply": _reply,
                        "mode": "offline_agent_loop",
                        "agent_status": _status,
                        "run_id": _run_id,
                        "model_called": True}
            _err = ("本地 agent_loop 未返回可交付内容。\n"
                    "原因：执行链返回空结果。\n"
                    "已尝试：手机本地 agent_loop 运行。\n"
                    "下一步：检查模型配置后重试。\n"
                    "错误码：E_MOBILE_AGENT_EMPTY")
            add_message(cid, "assistant", _err)
            return {"conversation_id": cid, "assistant_reply": _err,
                    "mode": "offline_agent_loop_error", "model_called": False,
                    "error_code": "E_MOBILE_AGENT_EMPTY"}
        except Exception as _exc:
            _err = ("本地 agent_loop 执行失败：" + str(_exc)[:400] + "\n"
                    "原因：手机本地 agent_loop 运行异常。\n"
                    "已尝试：手机本地 agent_loop 运行。\n"
                    "下一步：检查模型配置/网络后重试。\n"
                    "错误码：E_MOBILE_AGENT_LOOP_FAILED")
            try:
                add_message(cid, "assistant", _err)
            except Exception:
                pass
            return {"conversation_id": cid, "assistant_reply": _err,
                    "mode": "offline_agent_loop_error", "model_called": False,
                    "error_code": "E_MOBILE_AGENT_LOOP_FAILED"}
    # P0-3: do not silently downgrade HZ full-agent chat to the one-shot
    # chat_reply path. Mobile local full SASES/agent_loop is P1-2; until then
    # show a structured, visible failure instead of pretending it is a full run.
    err = ("离线模式不可用：手机本地完整 agent_loop 尚未装配。\n"
           "原因：当前手机端只有单次 chat_reply，不能满足完整工具执行和过程。\n"
           "已尝试：HZ 完整聊天（当前不可用）。\n"
           "下一步：连接 HZ 完整聊天，或等待 P1-2 手机本地完整 SASES。\n"
           "错误码：E_OFFLINE_AGENT_UNAVAILABLE")
    try:
        add_message(cid, "assistant", err)
    except Exception:
        pass
    return {"conversation_id": cid, "assistant_reply": err,
            "mode": "offline_agent_unavailable", "model_called": False,
            "error_code": "E_OFFLINE_AGENT_UNAVAILABLE",
            "attempted": ["hz_agent"], "next": "connect_hz_or_p1_2"}


# ---------------------------------------------------------------------------
# Message hub sync (HZ as the message center)
# ---------------------------------------------------------------------------

def _message_hub_tables(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS message_hub_conversation_links ("
        "local_conversation_id INTEGER PRIMARY KEY,"
        "hz_conversation_id INTEGER UNIQUE,"
        "client_uid TEXT UNIQUE,"
        "updated_at TEXT NOT NULL)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS message_hub_message_links ("
        "local_message_id INTEGER PRIMARY KEY,"
        "hz_message_id INTEGER UNIQUE,"
        "client_uid TEXT UNIQUE,"
        "updated_at TEXT NOT NULL)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS message_hub_state ("
        "id INTEGER PRIMARY KEY CHECK(id=1),"
        "device_id TEXT NOT NULL DEFAULT '',"
        "after_message_id INTEGER NOT NULL DEFAULT 0,"
        "last_error TEXT NOT NULL DEFAULT '',"
        "updated_at TEXT NOT NULL DEFAULT '')"
    )


def _message_hub_state():
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        _message_hub_tables(cur)
        row = cur.execute(
            "SELECT device_id,after_message_id,last_error,updated_at "
            "FROM message_hub_state WHERE id=1"
        ).fetchone()
        if not row:
            cur.execute(
                "INSERT INTO message_hub_state(id,device_id,after_message_id,last_error,updated_at) "
                "VALUES(1,'',0,'','')"
            )
            row = {"device_id": "", "after_message_id": 0, "last_error": "", "updated_at": ""}
        state = dict(row)
        if not str(state.get("device_id") or "").strip():
            device_id = "mobile-" + uuid.uuid4().hex
            cur.execute(
                "UPDATE message_hub_state SET device_id=?,updated_at=? WHERE id=1",
                (device_id, _now()),
            )
            state["device_id"] = device_id
    return state


def _message_hub_set_state(after_message_id=None, last_error=None):
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        _message_hub_tables(cur)
        row = cur.execute(
            "SELECT after_message_id,last_error FROM message_hub_state WHERE id=1"
        ).fetchone()
        cur_after = int(row["after_message_id"] or 0) if row else 0
        cur_error = str(row["last_error"] or "") if row else ""
        new_after = cur_after if after_message_id is None else int(after_message_id or 0)
        new_error = cur_error if last_error is None else str(last_error or "")[:500]
        cur.execute(
            "INSERT INTO message_hub_state(id,device_id,after_message_id,last_error,updated_at) "
            "VALUES(1,'',?,?,?) ON CONFLICT(id) DO UPDATE SET after_message_id=excluded.after_message_id,"
            "last_error=excluded.last_error,updated_at=excluded.updated_at",
            (new_after, new_error, _now()),
        )


def _message_hub_source():
    """Return (base_url, token) from remote_hz_sources, or (None, None)."""
    row = _remote_hz_row()
    if not row or not row.get("url") or not row.get("enabled"):
        return None, None
    token = ""
    try:
        token = _secure_decrypt(row.get("token_encrypted") or "") if row.get("token_encrypted") else ""
    except Exception:
        token = ""
    if not token:
        return None, None
    return str(row.get("url") or "").rstrip("/"), token


def _message_hub_request(method, path, token, body=None, query=""):
    base, _ = _message_hub_source()
    if not base:
        return {"ok": False, "error": "remote HZ not configured"}
    url = base + path + (("?" + query) if query else "")
    data = None
    headers = {"Accept": "application/json", "Authorization": "Bearer " + token}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    status = 502
    error = ""
    payload = None
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            status = int(getattr(response, "status", 200))
            raw = response.read().decode("utf-8", "replace")
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            raise ValueError("message hub returned non-JSON object")
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        try:
            error = exc.read().decode("utf-8", "replace")[:500]
        except Exception:
            error = str(exc)
    except Exception as exc:
        error = str(exc)[:500]
    if error:
        return {"ok": False, "status": status if status >= 400 else 502, "error": error}
    return {"ok": True, "status": status, "data": payload}


def _message_hub_attachments_out(value):
    if value is None:
        return []
    if isinstance(value, (list, dict)):
        return value
    text = str(value).strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except Exception:
        return text
    return parsed if isinstance(parsed, (list, dict)) else text


def _message_hub_primary_agent_id():
    from core.db import db_cursor
    try:
        with db_cursor() as cur:
            row = cur.execute(
                "SELECT primary_agent_id FROM user_settings WHERE user_id=?", (_local_user,)
            ).fetchone()
        return str(row["primary_agent_id"] or "") if row else ""
    except Exception:
        return ""


def _message_hub_push_local(device_id):
    """Push local conversations/messages that have no HZ mapping yet."""
    from core.db import db_cursor
    stats = {"conversations_pushed": 0, "messages_pushed": 0, "errors": 0}
    with db_cursor() as cur:
        _message_hub_tables(cur)
        convs = cur.execute(
            "SELECT id,title,created_at,updated_at FROM conversations "
            "WHERE user_id=? ORDER BY id ASC", (_local_user,)
        ).fetchall()
        links = {
            int(r["local_conversation_id"]): dict(r)
            for r in cur.execute(
                "SELECT local_conversation_id,hz_conversation_id,client_uid "
                "FROM message_hub_conversation_links"
            ).fetchall()
        }
    pending_convs = []
    for row in convs:
        cid = int(row["id"])
        link = links.get(cid)
        if link and link.get("hz_conversation_id"):
            continue
        client_uid = (link or {}).get("client_uid") or (
            "mobile:%s:c:%d" % (device_id, cid)
        )
        pending_convs.append({
            "local_id": cid,
            "client_uid": client_uid,
            "title": str(row["title"] or ""),
            "created_at": str(row["created_at"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        })
    for start in range(0, len(pending_convs), _MESSAGE_HUB_CONV_BATCH):
        batch = pending_convs[start:start + _MESSAGE_HUB_CONV_BATCH]
        with db_cursor(commit=True) as cur:
            _message_hub_tables(cur)
            for item in batch:
                cur.execute(
                    "INSERT INTO message_hub_conversation_links"
                    "(local_conversation_id,hz_conversation_id,client_uid,updated_at) "
                    "VALUES(?,NULL,?,?) ON CONFLICT(local_conversation_id) DO UPDATE SET "
                    "client_uid=excluded.client_uid,updated_at=excluded.updated_at",
                    (item["local_id"], item["client_uid"], _now()),
                )
        base, token = _message_hub_source()
        if not base:
            return stats
        result = _message_hub_request(
            "POST", _MESSAGE_HUB_PUSH_PATH, token,
            body={"device_id": device_id, "conversations": [
                {"client_uid": i["client_uid"], "title": i["title"],
                 "created_at": i["created_at"], "updated_at": i["updated_at"]}
                for i in batch
            ], "messages": []},
        )
        if not result.get("ok"):
            stats["errors"] += 1
            _message_hub_set_state(last_error=result.get("error") or "message hub push failed")
            continue
        returned = (result.get("data") or {}).get("conversations") or []
        by_uid = {str(r.get("client_uid") or ""): r for r in returned if isinstance(r, dict)}
        with db_cursor(commit=True) as cur:
            _message_hub_tables(cur)
            for item in batch:
                res = by_uid.get(item["client_uid"])
                if not res:
                    continue
                hz_id = res.get("conversation_id")
                if hz_id:
                    cur.execute(
                        "UPDATE message_hub_conversation_links SET hz_conversation_id=?,updated_at=? "
                        "WHERE local_conversation_id=?",
                        (int(hz_id), _now(), item["local_id"]),
                    )
                    stats["conversations_pushed"] += 1

    # Messages: only inside conversations that already have a link.
    with db_cursor() as cur:
        _message_hub_tables(cur)
        conv_links = {
            int(r["local_conversation_id"]): dict(r)
            for r in cur.execute(
                "SELECT local_conversation_id,client_uid FROM message_hub_conversation_links "
                "WHERE client_uid IS NOT NULL AND client_uid<>''"
            ).fetchall()
        }
        if not conv_links:
            return stats
        placeholders = ",".join("?" for _ in conv_links)
        rows = cur.execute(
            "SELECT m.id,m.conversation_id,m.sender,m.content,m.attachments,m.created_at "
            "FROM messages m LEFT JOIN message_hub_message_links ml ON ml.local_message_id=m.id "
            "WHERE ml.local_message_id IS NULL AND m.conversation_id IN (%s) "
            "ORDER BY m.id ASC LIMIT ?" % placeholders,
            list(conv_links.keys()) + [_MESSAGE_HUB_BATCH],
        ).fetchall()
    pending_msgs = []
    for row in rows:
        mid = int(row["id"])
        conv_link = conv_links.get(int(row["conversation_id"]))
        if not conv_link:
            continue
        pending_msgs.append({
            "local_id": mid,
            "client_uid": "mobile:%s:m:%d" % (device_id, mid),
            "conversation_uid": str(conv_link.get("client_uid") or ""),
            "sender": str(row["sender"] or "user"),
            "content": str(row["content"] or ""),
            "attachments": _message_hub_attachments_out(row["attachments"]),
            "created_at": str(row["created_at"] or ""),
        })
    if not pending_msgs:
        return stats
    base, token = _message_hub_source()
    if not base:
        return stats
    result = _message_hub_request(
        "POST", _MESSAGE_HUB_PUSH_PATH, token,
        body={"device_id": device_id, "conversations": [], "messages": [
            {"client_uid": i["client_uid"], "conversation_uid": i["conversation_uid"],
             "sender": i["sender"], "content": i["content"],
             "attachments": i["attachments"], "created_at": i["created_at"]}
            for i in pending_msgs
        ]},
    )
    if not result.get("ok"):
        stats["errors"] += 1
        _message_hub_set_state(last_error=result.get("error") or "message hub push failed")
        return stats
    returned = (result.get("data") or {}).get("messages") or []
    by_uid = {str(r.get("client_uid") or ""): r for r in returned if isinstance(r, dict)}
    with db_cursor(commit=True) as cur:
        _message_hub_tables(cur)
        for item in pending_msgs:
            res = by_uid.get(item["client_uid"])
            if not res or not res.get("message_id"):
                continue
            cur.execute(
                "INSERT INTO message_hub_message_links"
                "(local_message_id,hz_message_id,client_uid,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(local_message_id) DO UPDATE SET hz_message_id=excluded.hz_message_id,"
                "updated_at=excluded.updated_at",
                (item["local_id"], int(res["message_id"]), item["client_uid"], _now()),
            )
            stats["messages_pushed"] += 1
    return stats


def _message_hub_pull_remote(device_id):
    """Pull HZ conversations/messages into the local store."""
    from core.db import db_cursor
    stats = {"conversations_imported": 0, "messages_imported": 0, "pages": 0}
    state = _message_hub_state()
    after = int(state.get("after_message_id") or 0)
    primary_agent = _message_hub_primary_agent_id()
    for _page in range(_MESSAGE_HUB_MAX_PAGES):
        base, token = _message_hub_source()
        if not base:
            break
        query = urllib.parse.urlencode({"after_message_id": after, "limit": _MESSAGE_HUB_BATCH})
        result = _message_hub_request("GET", _MESSAGE_HUB_EXPORT_PATH, token, query=query)
        if not result.get("ok"):
            _message_hub_set_state(last_error=result.get("error") or "message hub export failed")
            break
        data = result.get("data") or {}
        stats["pages"] += 1
        convs = data.get("conversations") or []
        msgs = data.get("messages") or []
        with db_cursor(commit=True) as cur:
            _message_hub_tables(cur)
            for conv in convs:
                if not isinstance(conv, dict):
                    continue
                hz_cid = conv.get("id")
                if not hz_cid:
                    continue
                hz_cid = int(hz_cid)
                link = cur.execute(
                    "SELECT local_conversation_id,client_uid FROM message_hub_conversation_links "
                    "WHERE hz_conversation_id=?", (hz_cid,)
                ).fetchone()
                if link:
                    local_cid = int(link["local_conversation_id"])
                    client_uid = str(conv.get("client_uid") or "")
                    if client_uid and client_uid != str(link["client_uid"] or ""):
                        cur.execute(
                            "UPDATE message_hub_conversation_links SET client_uid=?,updated_at=? "
                            "WHERE local_conversation_id=?",
                            (client_uid, _now(), local_cid),
                        )
                    continue
                title = str(conv.get("title") or "HZ 会话")
                created_at = str(conv.get("created_at") or "") or _now()
                updated_at = str(conv.get("updated_at") or "") or created_at
                cur.execute(
                    "INSERT INTO conversations(user_id,agent_id,title,created_at,updated_at) "
                    "VALUES(?,?,?,?,?)",
                    (_local_user, primary_agent or None, title, created_at, updated_at),
                )
                local_cid = int(cur.lastrowid)
                cur.execute(
                    "INSERT INTO message_hub_conversation_links"
                    "(local_conversation_id,hz_conversation_id,client_uid,updated_at) "
                    "VALUES(?,?,?,?)",
                    (local_cid, hz_cid, str(conv.get("client_uid") or "") or None, _now()),
                )
                stats["conversations_imported"] += 1
            for msg in msgs:
                if not isinstance(msg, dict):
                    continue
                hz_mid = msg.get("id")
                if not hz_mid:
                    continue
                hz_mid = int(hz_mid)
                exists = cur.execute(
                    "SELECT local_message_id FROM message_hub_message_links WHERE hz_message_id=?",
                    (hz_mid,),
                ).fetchone()
                if exists:
                    continue
                hz_cid = msg.get("conversation_id")
                if not hz_cid:
                    continue
                conv_link = cur.execute(
                    "SELECT local_conversation_id FROM message_hub_conversation_links "
                    "WHERE hz_conversation_id=?", (int(hz_cid),)
                ).fetchone()
                if not conv_link:
                    continue
                local_cid = int(conv_link["local_conversation_id"])
                sender = str(msg.get("sender") or "user")
                if sender not in ("user", "assistant"):
                    sender = "assistant"
                content = str(msg.get("content") or "")
                attachments = msg.get("attachments")
                if not isinstance(attachments, (list, dict)):
                    attachments = _message_hub_attachments_out(attachments)
                created_at = str(msg.get("created_at") or "") or _now()
                cur.execute(
                    "INSERT INTO messages(conversation_id,sender,content,attachments,msg_type,created_at,process_json) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (local_cid, sender, content,
                     json.dumps(attachments, ensure_ascii=False), "standard", created_at,
                     msg.get("process_json") or None),
                )
                local_mid = int(cur.lastrowid)
                cur.execute(
                    "INSERT INTO message_hub_message_links"
                    "(local_message_id,hz_message_id,client_uid,updated_at) VALUES(?,?,?,?)",
                    (local_mid, hz_mid, str(msg.get("client_uid") or "") or None, _now()),
                )
                stats["messages_imported"] += 1
        next_after = data.get("next_after_message_id")
        if next_after is None:
            next_after = after
        next_after = int(next_after or 0)
        if next_after != after:
            after = next_after
            _message_hub_set_state(after_message_id=after, last_error="")
        if not data.get("has_more"):
            break
    return stats


def _message_hub_hydrate_process():
    """Fetch process_json from HZ conversation messages for linked local rows.

    The HZ message-hub export intentionally carries only transport fields; the
    per-turn thinking/tool process is available from HZ conversation history.
    """
    from core.db import db_cursor
    base, token = _message_hub_source()
    if not base or not token:
        return {"updated": 0}
    updated = 0
    try:
        with db_cursor() as cur:
            _message_hub_tables(cur)
            hz_ids = [int(r["hz_conversation_id"]) for r in cur.execute(
                "SELECT DISTINCT hz_conversation_id FROM message_hub_conversation_links "
                "WHERE hz_conversation_id IS NOT NULL ORDER BY hz_conversation_id"
            ).fetchall()]
        for hz_cid in hz_ids:
            result = _message_hub_request(
                "GET", f"/messages/conversations/{hz_cid}/messages", token,
                query="limit=200",
            )
            if not result.get("ok"):
                continue
            for m in ((result.get("data") or {}).get("messages") or []):
                if not isinstance(m, dict):
                    continue
                proc = m.get("process_json")
                if not proc:
                    continue
                if not isinstance(proc, str):
                    proc = json.dumps(proc, ensure_ascii=False)
                try:
                    hz_mid = int(m.get("id") or 0)
                except Exception:
                    continue
                if not hz_mid:
                    continue
                with db_cursor(commit=True) as cur:
                    _message_hub_tables(cur)
                    cur.execute(
                        "UPDATE messages SET process_json=? WHERE id=("
                        "SELECT local_message_id FROM message_hub_message_links WHERE hz_message_id=?)",
                        (proc, hz_mid),
                    )
                    updated += max(0, int(cur.rowcount or 0))
    except Exception:
        pass
    return {"updated": updated}


def message_hub_sync_once():
    """One full sync round: push local, then pull HZ. Never raises."""
    base, token = _message_hub_source()
    if not base or not token:
        return {"ok": False, "skipped": True, "reason": "remote HZ not configured"}
    with _MESSAGE_HUB_LOCK:
        try:
            state = _message_hub_state()
            device_id = str(state.get("device_id") or "")
            push_stats = _message_hub_push_local(device_id)
            pull_stats = _message_hub_pull_remote(device_id)
            process_stats = _message_hub_hydrate_process()
            _message_hub_set_state(last_error="")
            return {"ok": True, "push": push_stats, "pull": pull_stats, "process": process_stats}
        except Exception as exc:
            try:
                _message_hub_set_state(last_error=str(exc)[:500])
            except Exception:
                pass
            return {"ok": False, "error": str(exc)[:500]}


def _message_hub_sync_loop():
    time.sleep(8)
    while True:
        try:
            base, token = _message_hub_source()
            if base and token:
                message_hub_sync_once()
        except Exception:
            pass
        time.sleep(60)


def start_message_hub_sync_loop():
    global _message_hub_sync_started
    if _message_hub_sync_started:
        return
    _message_hub_sync_started = True
    threading.Thread(target=_message_hub_sync_loop, daemon=True).start()
