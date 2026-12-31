"""Node graph API, scoped to the authenticated owner."""
import asyncio
import hashlib
import hmac
import secrets
import io
import json
import os
import time
import zipfile
from pathlib import Path as FilePath
from fastapi import APIRouter, Depends, HTTPException, File, UploadFile, Query
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from jose import jwt, JWTError

from ..auth_service import SECRET_KEY
from ..db import db_cursor
from ..services import node_graph_service, node_graph_intent_service, node_graph_context_service, node_graph_run_service, node_chat_service, media_service

router = APIRouter(prefix="/node-graphs", tags=["node-graphs"])
security = HTTPBearer()


def _user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> int:
    try:
        return int(jwt.decode(credentials.credentials, SECRET_KEY, algorithms=["HS256"]).get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")


def _sid(user_id: int) -> str:
    with db_cursor() as cur:
        cur.execute("SELECT sases_id FROM users WHERE id=?", (int(user_id),))
        r = cur.fetchone()
    return str(r["sases_id"]) if r else ""


def _pack_checksums(graph_json: bytes, assets: list[tuple[str, bytes]]) -> dict:
    out = {"graph.json": hashlib.sha256(graph_json).hexdigest()}
    for name, data in assets:
        out["assets/" + name] = hashlib.sha256(data).hexdigest()
    return out


def _pack_signature(checksums: dict) -> str:
    from ..auth_service import SECRET_KEY
    payload = json.dumps(checksums, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hmac.new(SECRET_KEY.encode("utf-8"), payload, hashlib.sha256).hexdigest()


class GraphBody(BaseModel):
    name: str = ""
    description: str = ""
    graph: dict = {}
    status: str = "draft"


class PatchBody(BaseModel):
    base_version: int
    ops: list = []


class IntentBody(BaseModel):
    request: str = ""
    attachments: list = []
    references: list = []
    agent_id: str = ""


class ChatMessageBody(BaseModel):
    role: str = "user"
    content: str = ""
    attachments: list = []
    references: list = []


class ImportGraphBody(BaseModel):
    version: int = 1
    name: str = ""
    description: str = ""
    graph: dict = {}


class GraphChatBody(BaseModel):
    content: str
    attachments: list | None = None
    references: list | None = None
    agent_id: str = ""


class GraphChatAppendBody(BaseModel):
    role: str = "assistant"
    content: str
    attachments: list | None = None
    references: list | None = None


class ImagePreviewBody(BaseModel):
    config: dict = {}


class RepairBody(BaseModel):
    node_id: str = ""
    error: str = ""


class RunBody(BaseModel):
    dry_run: bool = True
    approve: bool = False
    max_cost: float | None = None
    parent_run_id: str = ""
    conversation_id: int | None = None
    reuse_cache: bool = False


class AIDeliverBody(BaseModel):
    content: str
    attachments: list = []
    references: list = []
    agent_id: str = ""
    visibility: str = "public"
    node_kind: str = "user"
    stake_credits: float = 0.0
    price: float = 0.0
    max_cost: float | None = None
    execute: bool = False


class AIExecuteBody(BaseModel):
    visibility: str = "public"
    node_kind: str = "user"
    stake_credits: float = 0.0
    price: float = 0.0
    max_cost: float | None = None


@router.get("")
async def list_graphs(user_id: int = Depends(_user)):
    return {"graphs": node_graph_service.list_graphs(_sid(user_id))}


@router.post("")
async def create_graph(body: GraphBody, user_id: int = Depends(_user)):
    try:
        return node_graph_service.create_graph(_sid(user_id), body.name, body.description, body.graph)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/artifacts/{artifact_id}/content")
async def artifact_content(artifact_id: str, user_id: int = Depends(_user)):
    from ..services import node_job_service
    art = node_job_service.get_artifact(artifact_id)
    if not art:
        raise HTTPException(status_code=404, detail="artifact not found")
    if int(art.get("user_id") or 0) != int(user_id):
        raise HTTPException(status_code=403, detail="forbidden")
    p = FilePath(str(art.get("path") or ""))
    if not p.is_file():
        raise HTTPException(status_code=404, detail="artifact file missing")
    types = {".stl": "model/stl", ".mp3": "audio/mpeg", ".wav": "audio/wav",
             ".mp4": "video/mp4", ".webm": "video/webm", ".png": "image/png", ".jpg": "image/jpeg"}
    return FileResponse(str(p), media_type=types.get(p.suffix.lower(), "application/octet-stream"))


@router.get("/media/preview")
async def media_preview(path: str = Query(...), user_id: int = Depends(_user)):
    path = media_service.resolve_media_path(path)
    p = FilePath(path)
    try:
        p = p.resolve()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid path")
    allowed = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".mp4", ".webm", ".mov", ".mkv", ".stl",
               ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
    if not p.is_file() or p.suffix.lower() not in allowed:
        raise HTTPException(status_code=404, detail="media not found")
    return FileResponse(str(p))


@router.get("/{graph_uid}/export-pack")
async def export_pack(graph_uid: str, user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    graph = g.get("graph") or {}
    from ..services import upload_service
    assets = []
    plugins = set()
    for n in (graph.get("nodes") or []):
        ntype = str(n.get("node_type") or "")
        if ntype.startswith("si.media."):
            plugins.add("sases.media")
        cfg = n.get("config") or {}
        for key in ("path", "output"):
            value = str(cfg.get(key) or "")
            if value.startswith("/uploads/"):
                name = os.path.basename(value)
                src = os.path.join(upload_service.UPLOAD_DIR, name)
                if os.path.isfile(src) and name not in [a["name"] for a in assets]:
                    assets.append({"name": name, "path": value})
    graph_json = json.dumps(graph, ensure_ascii=False, indent=2).encode("utf-8")
    asset_bytes = []
    for a in assets:
        with open(os.path.join(upload_service.UPLOAD_DIR, a["name"]), "rb") as fh:
            asset_bytes.append((a["name"], fh.read()))
    checksums = _pack_checksums(graph_json, asset_bytes)
    manifest = {"format": "sasespack", "version": 1, "name": g.get("name") or "",
                "graph_uid": graph_uid, "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "assets": assets, "plugins": sorted(plugins),
                "checksums": checksums, "signature": _pack_signature(checksums)}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("graph.json", graph_json)
        for name, data in asset_bytes:
            zf.writestr("assets/" + name, data)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{graph_uid}.sasespack"'})


@router.post("/import-pack")
async def import_pack(file: UploadFile = File(...), user_id: int = Depends(_user)):
    try:
        raw = await file.read(5 * 1024 * 1024)
        if not raw:
            raise ValueError("empty package")
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            if "graph.json" not in zf.namelist():
                raise ValueError("graph.json missing")
            graph = json.loads(zf.read("graph.json").decode("utf-8"))
            name = "导入包"
            required_plugins = []
            if "manifest.json" in zf.namelist():
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                name = str(manifest.get("name") or name)
                pack_version = int(manifest.get("version") or 1)
                if pack_version > 1:
                    raise ValueError("unsupported sasespack version: " + str(pack_version))
                required_plugins = list(manifest.get("plugins") or [])
                checksums = manifest.get("checksums") or {}
                if checksums:
                    expected_sig = str(manifest.get("signature") or "")
                    if expected_sig and not hmac.compare_digest(expected_sig, _pack_signature(checksums)):
                        raise ValueError("package signature invalid")
                    if hashlib.sha256(zf.read("graph.json")).hexdigest() != checksums.get("graph.json"):
                        raise ValueError("graph checksum mismatch")
                    for member in zf.namelist():
                        if member.startswith("assets/") and member in checksums:
                            if hashlib.sha256(zf.read(member)).hexdigest() != checksums[member]:
                                raise ValueError("asset checksum mismatch: " + member)
            if required_plugins:
                from ..services import plugin_registry_service
                installed = {p["plugin_id"]: p for p in plugin_registry_service.list_plugins()}
                for plugin_id in required_plugins:
                    if plugin_id not in installed:
                        raise ValueError("required plugin missing: " + str(plugin_id))
                    if not installed[plugin_id].get("enabled"):
                        plugin_registry_service.set_enabled(str(plugin_id), True)
            from ..services import upload_service
            for member in zf.namelist():
                if not member.startswith("assets/"):
                    continue
                safe_name = os.path.basename(member)
                if not safe_name or safe_name in ("", ".", ".."):
                    continue
                dest = os.path.join(upload_service.UPLOAD_DIR, safe_name)
                if not os.path.isfile(dest):
                    with open(dest, "wb") as fh:
                        fh.write(zf.read(member))
        return node_graph_service.create_graph(_sid(user_id), name, "", graph)
    except (ValueError, KeyError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{graph_uid}/export")
async def export_graph(graph_uid: str, user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    return {"format": "sasesgraph", "version": 1, "name": g.get("name") or "",
            "description": g.get("description") or "", "graph": g.get("graph") or {},
            "source_graph_uid": graph_uid}


@router.post("/import")
async def import_graph(body: ImportGraphBody, user_id: int = Depends(_user)):
    try:
        return node_graph_service.create_graph(_sid(user_id), body.name or "导入图", body.description, body.graph)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{graph_uid}/chat")
async def list_chat(graph_uid: str, user_id: int = Depends(_user)):
    try:
        return {"messages": node_chat_service.list_messages(_sid(user_id), graph_uid)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc


@router.post("/{graph_uid}/chat")
async def add_chat(graph_uid: str, body: ChatMessageBody, user_id: int = Depends(_user)):
    try:
        return node_chat_service.add(_sid(user_id), graph_uid, body.role, body.content, body.attachments, body.references)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc


@router.get("/{graph_uid}/jobs")
async def jobs(graph_uid: str, user_id: int = Depends(_user)):
    if not node_graph_service.get_graph(_sid(user_id), graph_uid):
        raise HTTPException(status_code=404, detail="graph not found")
    from ..services import node_job_service
    return {"jobs": node_job_service.list_jobs(graph_uid)}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, user_id: int = Depends(_user)):
    from ..services import node_job_service
    job = node_job_service.get_job(job_id)
    if not job or int(job.get("user_id") or 0) != int(user_id):
        raise HTTPException(status_code=404, detail="job not found")
    try:
        return {"job": node_job_service.cancel_job(job_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{graph_uid}/artifacts")
async def artifacts(graph_uid: str, user_id: int = Depends(_user)):
    if not node_graph_service.get_graph(_sid(user_id), graph_uid):
        raise HTTPException(status_code=404, detail="graph not found")
    from ..services import node_job_service
    return {"artifacts": node_job_service.list_artifacts(graph_uid)}


@router.get("/{graph_uid}/results")
async def graph_results(graph_uid: str, user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    return {"results": node_graph_run_service.get_results(graph_uid)}


@router.get("/{graph_uid}/failures")
async def graph_failures(graph_uid: str, node_id: str = Query(""), error: str = Query(""),
                         user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    from ..services import node_graph_diagnostic_service
    return node_graph_diagnostic_service.collect(user_id, _sid(user_id), graph_uid, node_id, error)


@router.get("/{graph_uid}/quote")
async def quote_graph(graph_uid: str, user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    return {"graph_uid": graph_uid, **node_graph_run_service.quote_graph(g.get("graph") or {})}


@router.get("/{graph_uid}/runs")
async def list_runs(graph_uid: str, user_id: int = Depends(_user)):
    return {"runs": node_graph_run_service.list_runs(user_id, graph_uid)}


@router.get("/{graph_uid}/jobs")
async def list_graph_jobs(graph_uid: str, since: str = Query(""), user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    from ..services import node_job_service
    jobs = node_job_service.list_jobs(graph_uid)
    if since:
        jobs = [j for j in jobs if str(j.get("created_at") or "") >= since]
    return {"jobs": jobs}


@router.get("/{graph_uid}/runs/{run_id}")
async def get_run(graph_uid: str, run_id: str, user_id: int = Depends(_user)):
    r = node_graph_run_service.get_run(user_id, run_id)
    if not r or r.get("graph_uid") != graph_uid:
        raise HTTPException(status_code=404, detail="run not found")
    return r


@router.get("/{graph_uid}/schedule")
async def schedule_graph(graph_uid: str, user_id: int = Depends(_user)):
    from ..services import node_graph_schedule_service
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    try:
        return {"graph_uid": graph_uid, "layers": node_graph_schedule_service.layers(g.get("graph") or {})}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _migrate_node_chat(cid: int, graph_uid: str, owner: str) -> None:
    try:
        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM messages WHERE conversation_id=?", (int(cid),))
            if int(cur.fetchone()[0] or 0) > 0:
                return
            cur.execute("SELECT role,content,attachments_json,references_json FROM node_chat_messages WHERE owner_sases_id=? AND graph_uid=? ORDER BY id", (owner, graph_uid))
            rows = cur.fetchall()
        if not rows:
            return
        with db_cursor(commit=True) as cur:
            for r in rows:
                cur.execute("INSERT INTO messages(conversation_id,sender,content,attachments,references_json) VALUES(?,?,?,?,?)",
                            (int(cid), str(r["role"] or "user"), str(r["content"] or ""),
                             r["attachments_json"] or "[]", r["references_json"] or "[]"))
    except Exception as exc:
        print("[graph-chat] migrate skipped: " + str(exc))


@router.post("/{graph_uid}/chat/append")
async def graph_chat_append(graph_uid: str, body: GraphChatAppendBody, user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    cid = g.get("conversation_id")
    if not cid:
        from ..services import message_service
        cid = message_service.create_conversation(user_id, None, "节点图：" + str(g.get("name") or graph_uid))
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE node_graphs SET conversation_id=? WHERE graph_uid=?", (int(cid), graph_uid))
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO messages(conversation_id,sender,content,attachments,references_json) VALUES(?,?,?,?,?)",
                    (int(cid), str(body.role or "assistant"), str(body.content or ""),
                     json.dumps(body.attachments or [], ensure_ascii=False),
                     json.dumps(body.references or [], ensure_ascii=False)))
    return {"ok": True, "conversation_id": int(cid)}


@router.post("/{graph_uid}/chat/main")
async def graph_chat_main(graph_uid: str, body: GraphChatBody, user_id: int = Depends(_user)):
    from ..services import message_service
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    cid = g.get("conversation_id")
    if not cid:
        cid = message_service.create_conversation(user_id, None, "节点图：" + str(g.get("name") or graph_uid))
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE node_graphs SET conversation_id=? WHERE graph_uid=?", (int(cid), graph_uid))
    _migrate_node_chat(int(cid), graph_uid, _sid(user_id))
    before_version = g.get("version")
    applied_ops = []
    _planner_text = body.content
    try:
        _ref_ids = [str(r.get("id") or "") for r in (body.references or [])
                    if isinstance(r, dict) and r.get("id")]
        _failure_words = ("报错", "错误", "失败", "修复", "有问题", "不输出", "没输出", "中断", "异常")
        _wants_diag = any(w in str(body.content or "") for w in _failure_words)
        if _wants_diag or _ref_ids:
            from ..services import node_graph_diagnostic_service
            _diag = node_graph_diagnostic_service.collect(
                user_id, _sid(user_id), graph_uid, _ref_ids[0] if _ref_ids else "", "")
            _fail_ids = {str(x.get("id") or "") for x in (_diag.get("failures") or [])}
            if _diag.get("has_failure") and (_wants_diag or any(x in _fail_ids for x in _ref_ids)):
                _planner_text += "\n【最近运行失败诊断】\n" + str(_diag.get("summary") or "")[:2500]
    except Exception as exc:
        print("[graph-chat] diagnostic context failed: " + str(exc))
    try:
        _proposal = await node_graph_intent_service.propose(
            user_id, _sid(user_id), graph_uid, _planner_text,
            body.attachments or [], body.references or [], body.agent_id or "")
        _ops = _proposal.get("ops") or []
    except Exception as exc:
        _ops = []
        print("[graph-chat] planner skipped: " + str(exc))
    if _ops:
        try:
            _g2 = node_graph_service.apply_patch(_sid(user_id), graph_uid, int(g.get("version") or 1), _ops)
        except Exception as exc:
            _g2 = None
            print("[graph-chat] planner apply failed: " + str(exc))
        if _g2 is not None:
            applied_ops = list(_ops)
            try:
                node_chat_service.add(_sid(user_id), graph_uid, "user", body.content,
                                      body.attachments or [], body.references or [])
                _reply = ("已根据你的描述更新节点图（%d 个修改）。点击「运行」即可预览，"
                          "是否发布到智维空间由你决定。" % len(_ops))
                node_chat_service.add(_sid(user_id), graph_uid, "assistant", _reply, [], [])
            except Exception as exc:
                print("[graph-chat] node chat persist failed: " + str(exc))
                _reply = "已更新节点图（%d 个修改），点击「运行」预览。" % len(_ops)
            try:
                with db_cursor(commit=True) as cur:
                    cur.execute("INSERT INTO messages(conversation_id,sender,content,msg_type,attachments,references_json) VALUES(?,?,?,?,?,?)",
                                (int(cid), "user", body.content, "standard",
                                 json.dumps(body.attachments or [], ensure_ascii=False),
                                 json.dumps(body.references or [], ensure_ascii=False)))
                    cur.execute("INSERT INTO messages(conversation_id,sender,content,msg_type,attachments,references_json) VALUES(?,?,?,?,?,?)",
                                (int(cid), "assistant", _reply, "standard", "[]", "[]"))
            except Exception as exc:
                print("[graph-chat] message persist failed: " + str(exc))
            return {"conversation_id": int(cid), "reply": _reply, "user_message": body.content,
                    "run_id": "", "status": "completed", "ops": applied_ops,
                    "graph_changed": True, "version": _g2.get("version")}
    quote = ("【节点编辑器上下文】graph_uid=" + graph_uid +
             "\n当前图：" + node_graph_context_service.build(
                 g.get("graph") or {}, text=body.content, max_chars=6000) +
             "\n本对话的节点图修改由 SASES 的目录感知规划器优先处理。"
             "这里只做解释、澄清或缺口说明；不要写代码文件、独立 HTML 或源码，也不要声称可调用不存在的 graph_get/graph_patch/graph_run 工具。"
             "\n只读发现工具：node.catalog（实时节点类型/端口/配置）、node.gaps（当前图开放缺口）。")
    try:
        from ..services import node_gap_service
        _gaps = node_gap_service.list_open(_sid(user_id), graph_uid, limit=5)
        if _gaps:
            quote += ("\n开放节点缺口：" + json.dumps([
                {"id": x.get("id"), "requirement": x.get("requirement") or "",
                 "message": (x.get("message") or "")[:500], "decision": x.get("decision")}
                for x in _gaps], ensure_ascii=False) +
                "\n节点图修改由目录感知规划器处理；这里只需解释这些缺口或说明需要补充的能力。")
    except Exception as exc:
        print("[graph-chat] node gap context failed: " + str(exc))
    try:
        res = await message_service.send_message(
            user_id=user_id, conversation_id=int(cid), agent_id=(body.agent_id or ""), content=body.content,
            quote_content=quote, references=body.references,
            attachments=body.attachments or [], max_steps=16)
        reply = res.get("assistant_reply") or ""
        status = res.get("status") or "completed"
        if status not in ("completed",) or "任务尚未达到最终失败条件" in reply or "等待审批" in reply or not reply:
            from ..services import chat_service
            try:
                text, _usage = await chat_service.call_default_agent_chat(user_id, body.content, return_usage=True)
                if text:
                    reply = str(text); status = "completed"
                    with db_cursor(commit=True) as cur:
                        cur.execute("UPDATE messages SET content=? WHERE id=(SELECT id FROM messages WHERE conversation_id=? AND sender='assistant' ORDER BY id DESC LIMIT 1)", (reply, int(cid)))
            except Exception as exc:
                print("[graph-chat] direct fallback failed: " + str(exc))
        g2 = node_graph_service.get_graph(_sid(user_id), graph_uid) or g
        changed = int(g2.get("version") or 0) != int(before_version or 0)
        if node_chat_service.is_node_gap_text(reply):
            gap = None
            try:
                from ..services import node_gap_service
                gap = node_gap_service.record(
                    _sid(user_id), graph_uid, reply, conversation_id=int(cid),
                    requirement=body.content)
            except Exception as exc:
                print("[graph-chat] node gap persist failed: " + str(exc))
            return {"conversation_id": int(cid), "reply": reply, "user_message": body.content,
                    "run_id": res.get("run_id") or "", "status": "blocked",
                    "error_code": "NODE_GAP", "node_gap": gap, "ops": [],
                    "graph_changed": changed, "version": g2.get("version")}
        if not changed and node_chat_service.is_explicit_add_request(body.content):
            _fallback_type = ""
            _text = body.content.lower()
            for _keys, _ntype in (
                (("立方体", "cube"), "si.3d.box"),
                (("乐谱", "music score", "music_score"), "si.music.score"),
                (("图片合成", "图层合成", "composite"), "si.image.composite"),
                (("音频加载", "audio load"), "si.media.audio.load"),
                (("视频加载", "video load"), "si.media.video.load"),
                (("导出", "export"), "si.3d.export"),
                (("文档读取", "document read"), "si.document.read"),
            ):
                if any(_k in _text for _k in _keys):
                    _fallback_type = _ntype
                    break
            if not _fallback_type:
                try:
                    for _node in node_catalog_service.list_nodes(_sid(user_id)):
                        _title = str(_node.get("title") or "")
                        if _title and _title in body.content:
                            _fallback_type = str(_node.get("node_uid") or "")
                            break
                except Exception as exc:
                    print("[graph-chat] catalog fallback skipped: " + str(exc))
            if _fallback_type:
                try:
                    _cfg = {"width": 20, "depth": 20, "height": 20} if _fallback_type == "si.3d.box" else {}
                    _nid = "n_" + secrets.token_hex(3)
                    ops = [{"op": "add_node", "id": _nid, "node_type": _fallback_type,
                            "x": 320, "y": 200, "z": 0, "config": _cfg}]
                    if _fallback_type == "si.3d.box" and ("导出" in body.content or "export" in _text or "stl" in _text):
                        _eid = "n_" + secrets.token_hex(3)
                        ops += [{"op": "add_node", "id": _eid, "node_type": "si.3d.export",
                                 "x": 560, "y": 200, "z": 0, "config": {}},
                                {"op": "connect", "from": _nid, "to": _eid}]
                    if any(_k in body.content.lower() for _k in ("输出", "最终结果", "final output", "output")):
                        _oid = "n_" + secrets.token_hex(3)
                        ops += [{"op": "add_node", "id": _oid, "node_type": "si.output",
                                 "x": 800, "y": 200, "z": 0, "config": {}},
                                {"op": "connect", "from": _nid, "to": _oid, "from_port": "out", "to_port": "any"}]
                    node_graph_service.apply_patch(_sid(user_id), graph_uid, int(g2.get("version") or 1), ops)
                    applied_ops = list(ops)
                    changed = True
                    reply = "已更新图，点击运行执行。"
                    status = "completed"
                except Exception as exc:
                    print("[graph-chat] deterministic fallback failed: " + str(exc))
            if not changed and (not reply or "达到步数上限" in reply or "任务尚未达到" in reply):
                ops = []
                for _attempt in range(2):
                    try:
                        proposal = await node_graph_intent_service.propose(user_id, _sid(user_id), graph_uid, body.content,
                                                                          body.attachments, body.references, "")
                        ops = proposal.get("ops") or []
                    except Exception as exc:
                        print("[graph-chat] intent fallback skipped: " + str(exc))
                    if ops:
                        break
                try:
                    if ops:
                        node_graph_service.apply_patch(_sid(user_id), graph_uid, int(g2.get("version") or 1), ops)
                        applied_ops = list(ops)
                        changed = True
                        reply = "已更新图，点击运行执行。"
                        status = "completed"
                except Exception as exc:
                    print("[graph-chat] intent fallback apply failed: " + str(exc))
        if changed:
            reply = "已更新图，点击运行执行。"
            status = "completed"
        return {"conversation_id": int(cid), "reply": reply or "主 AGI 暂无回复",
                "user_message": res.get("user_message") or body.content,
                "run_id": res.get("run_id") or "", "status": status, "ops": applied_ops,
                "graph_changed": changed, "version": g2.get("version")}
    except Exception as exc:
        import traceback; print("[graph-chat] " + traceback.format_exc())
        raise HTTPException(status_code=502, detail="主 AGI 暂时不可用：" + (str(exc) or type(exc).__name__)) from exc


@router.post("/{graph_uid}/chat/main/stream")
async def graph_chat_main_stream(graph_uid: str, body: GraphChatBody, user_id: int = Depends(_user)):
    """DSH-style progress wrapper around the planner-first node graph chat."""
    def _sse(obj):
        return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"

    async def _events():
        started = time.perf_counter()
        yield _sse({"type": "status", "stage": "planning",
                    "text": "正在读取节点图、节点能力与失败诊断…"})
        try:
            result = await graph_chat_main(graph_uid, body, user_id)
        except HTTPException as exc:
            yield _sse({"type": "error", "error": str(exc.detail)[:500]})
            return
        except Exception as exc:
            yield _sse({"type": "error", "error": (str(exc) or type(exc).__name__)[:500]})
            return
        ops = result.get("ops") or []
        if ops:
            yield _sse({"type": "status", "stage": "applied",
                        "text": "已应用 %d 个节点图修改…" % len(ops)})
        yield _sse({"type": "status", "stage": "finalizing", "text": "正在整理节点图修改…"})
        yield _sse({"type": "trace", "stage": "result", "ops": len(ops),
                    "graph_changed": bool(result.get("graph_changed")),
                    "version": result.get("version"), "status": result.get("status"),
                    "elapsed_ms": int((time.perf_counter() - started) * 1000)})
        yield _sse({"type": "result", "data": result})

    return StreamingResponse(
        _events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class NodeGapDecisionBody(BaseModel):
    decision: str
    note: str = ""


@router.post("/{graph_uid}/node-gaps/{gap_id}/decision")
async def graph_node_gap_decision(graph_uid: str, gap_id: int, body: NodeGapDecisionBody,
                                  user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    from ..services import node_gap_service
    try:
        return node_gap_service.decide(_sid(user_id), graph_uid, gap_id,
                                       body.decision, body.note)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{graph_uid}/node-gaps")
async def graph_node_gaps(graph_uid: str, limit: int = Query(20, ge=1, le=100),
                           user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    from ..services import node_gap_service
    return {"node_gaps": node_gap_service.list_open(_sid(user_id), graph_uid, limit=limit)}


@router.post("/image-preview")
async def image_preview(body: ImagePreviewBody, user_id: int = Depends(_user)):
    from ..services import image_edit_service
    from fastapi.responses import Response
    try:
        out = image_edit_service.run_node("si.image.composite", body.config or {})
        data = FilePath(out["output"]).read_bytes()
        return Response(content=data, media_type="image/png")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{graph_uid}/repair")
async def repair_graph(graph_uid: str, body: RepairBody, user_id: int = Depends(_user)):
    from ..services import node_graph_repair_service
    try:
        return await node_graph_repair_service.propose(user_id, _sid(user_id), graph_uid, body.node_id, body.error)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{graph_uid}/run-async")
async def run_graph_async(graph_uid: str, body: RunBody, user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    run_id = "gr_" + secrets.token_hex(8)
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO node_graph_runs(run_id,graph_uid,user_id,status,created_at,parent_run_id,conversation_id) VALUES(?,?,?,?,?,?,?)",
                    (run_id, graph_uid, user_id, "queued", time.strftime("%Y-%m-%dT%H:%M:%S"), str(body.parent_run_id or ""), body.conversation_id))
    async def _task():
        try:
            await node_graph_run_service.run(user_id, _sid(user_id), graph_uid, body.dry_run, body.approve, body.max_cost, body.parent_run_id, body.conversation_id, run_id, reuse_cache=bool(body.reuse_cache))
        except Exception as exc:
            import traceback; print("[run-async] " + traceback.format_exc())
            with db_cursor(commit=True) as cur:
                cur.execute("UPDATE node_graph_runs SET status='failed',result_json=?,finished_at=? WHERE run_id=?",
                            (json.dumps([{"ok": False, "error": str(exc)[:500]}], ensure_ascii=False), time.strftime("%Y-%m-%dT%H:%M:%S"), run_id))
    asyncio.create_task(_task())
    return {"graph_uid": graph_uid, "run_id": run_id, "status": "queued", "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}


@router.post("/{graph_uid}/run")
async def run_graph(graph_uid: str, body: RunBody, user_id: int = Depends(_user)):
    try:
        return await node_graph_run_service.run(user_id, _sid(user_id), graph_uid, body.dry_run, body.approve, body.max_cost, body.parent_run_id, body.conversation_id, reuse_cache=bool(body.reuse_cache))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{graph_uid}/intent")
async def graph_intent(graph_uid: str, body: IntentBody, user_id: int = Depends(_user)):
    """Deprecated compatibility alias for the main-owned graph chat pipeline.

    The old intent-only proposal path must not become a second graph writer.
    Keep the legacy response keys for older callers while running the main AGI
    handler, including NODE_GAP and explicit-add safety.
    """
    result = await graph_chat_main(
        graph_uid,
        GraphChatBody(content=body.request or "", attachments=body.attachments,
                      references=body.references, agent_id=body.agent_id or ""),
        user_id,
    )
    result = dict(result or {})
    result.setdefault("graph_uid", graph_uid)
    result["base_version"] = result.get("version")
    result["usage"] = {}
    result["legacy_route"] = "/intent"
    return result


async def _execute_ai_graph(user_id: int, sid: str, graph_uid: str, body, g2: dict, ops: list) -> dict:
    quote = node_graph_run_service.quote_graph(g2.get("graph") or {})
    max_cost = body.max_cost if body.max_cost is not None else float(quote.get("estimated_cost") or 0)
    run = await node_graph_run_service.run(
        user_id, sid, graph_uid, dry_run=False, approve=True, max_cost=max_cost,
        parent_run_id="", conversation_id=g2.get("conversation_id"), run_id="", group_depth=0)
    from ..services import node_graph_repair_service
    repairs = []
    for _attempt in range(2):
        if str(run.get("status") or "") == "completed":
            break
        failed = next((x for x in (run.get("results") or [])
                       if isinstance(x, dict) and x.get("ok") is False and x.get("id")), None)
        if not failed:
            break
        try:
            repair = await node_graph_repair_service.propose(
                user_id, sid, graph_uid, str(failed.get("id") or ""), str(failed.get("error") or ""))
            rops = repair.get("ops") or []
            if not rops:
                break
            g2 = node_graph_service.apply_patch(sid, graph_uid, int(g2.get("version") or 0), rops)
            repairs.append({"node_id": failed.get("id") or "", "error": failed.get("error") or "", "ops": rops})
            q2 = node_graph_run_service.quote_graph(g2.get("graph") or {})
            mcost = body.max_cost if body.max_cost is not None else float(q2.get("estimated_cost") or 0)
            run = await node_graph_run_service.run(
                user_id, sid, graph_uid, dry_run=False, approve=True, max_cost=mcost,
                parent_run_id="", conversation_id=g2.get("conversation_id"), run_id="", group_depth=0)
        except Exception:
            break
    if str(run.get("status") or "") != "completed":
        return {"ok": False, "graph_uid": graph_uid, "ops": ops, "repairs": repairs,
                "graph": g2.get("graph") or {}, "run": run, "publish": None}
    from ..services import node_workspace_service
    publish = node_workspace_service.publish_graph(
        sid, graph_uid, g2.get("graph") or {}, g2.get("name") or "", int(g2.get("version") or 1),
        body.visibility, [], body.node_kind, float(body.stake_credits or 0), float(body.price or 0))
    return {"ok": True, "graph_uid": graph_uid, "ops": ops, "repairs": repairs,
            "graph": g2.get("graph") or {}, "run": run, "publish": publish}


@router.post("/{graph_uid}/ai-deliver")
async def ai_deliver(graph_uid: str, body: AIDeliverBody, user_id: int = Depends(_user)):
    """Natural language -> white-box graph -> run -> publish in one request."""
    sid = _sid(user_id)
    g = node_graph_service.get_graph(sid, graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    try:
        proposal = await node_graph_intent_service.propose(
            user_id, sid, graph_uid, body.content, body.attachments, body.references, body.agent_id)
        ops = proposal.get("ops") or []
        if not ops:
            raise HTTPException(status_code=400, detail="AI generated no graph changes")
        g2 = node_graph_service.apply_patch(sid, graph_uid, int(g.get("version") or 1), ops)
        quote = node_graph_run_service.quote_graph(g2.get("graph") or {})
        if not body.execute:
            return {"ok": True, "prepared": True, "graph_uid": graph_uid, "ops": ops,
                    "graph": g2.get("graph") or {}, "quote": quote, "run": None, "publish": None}
        return await _execute_ai_graph(user_id, sid, graph_uid, body, g2, ops)
    except HTTPException:
        raise
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        import traceback
        print("[ai-deliver] " + traceback.format_exc())
        raise HTTPException(status_code=502, detail="AI 交付失败：" + (str(exc) or type(exc).__name__)[:200]) from exc


@router.post("/{graph_uid}/ai-execute")
async def ai_execute(graph_uid: str, body: AIExecuteBody, user_id: int = Depends(_user)):
    sid = _sid(user_id)
    g = node_graph_service.get_graph(sid, graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    if not ((g.get("graph") or {}).get("nodes") or []):
        raise HTTPException(status_code=400, detail="graph is empty")
    try:
        return await _execute_ai_graph(user_id, sid, graph_uid, body, g, [])
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        import traceback
        print("[ai-execute] " + traceback.format_exc())
        raise HTTPException(status_code=502, detail="AI 执行失败：" + (str(exc) or type(exc).__name__)[:200]) from exc


@router.get("/{graph_uid}/versions")
async def list_graph_versions(graph_uid: str, user_id: int = Depends(_user)):
    try:
        return {"versions": node_graph_service.list_versions(_sid(user_id), graph_uid)}
    except KeyError:
        raise HTTPException(status_code=404, detail="graph not found")


@router.get("/{graph_uid}/versions/{version}")
async def get_graph_version(graph_uid: str, version: int, user_id: int = Depends(_user)):
    try:
        snap = node_graph_service.get_version(_sid(user_id), graph_uid, version)
    except KeyError:
        raise HTTPException(status_code=404, detail="graph not found")
    if not snap:
        raise HTTPException(status_code=404, detail="version not found")
    return snap


@router.delete("/{graph_uid}/versions/{version}")
async def delete_graph_version(graph_uid: str, version: int, user_id: int = Depends(_user)):
    try:
        node_graph_service.delete_version(_sid(user_id), graph_uid, version)
        return {"ok": True, "version": version}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{graph_uid}/versions/{version}/restore")
async def restore_graph_version(graph_uid: str, version: int, user_id: int = Depends(_user)):
    try:
        graph = node_graph_service.restore_version(_sid(user_id), graph_uid, version)
    except KeyError:
        raise HTTPException(status_code=404, detail="version not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return graph


@router.post("/{graph_uid}/patch")
async def patch_graph(graph_uid: str, body: PatchBody, user_id: int = Depends(_user)):
    try:
        return node_graph_service.apply_patch(_sid(user_id), graph_uid, body.base_version, body.ops)
    except node_graph_service.VersionConflict as exc:
        raise HTTPException(status_code=409, detail="version conflict") from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{graph_uid}")
async def get_graph(graph_uid: str, user_id: int = Depends(_user)):
    g = node_graph_service.get_graph(_sid(user_id), graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    return g


@router.patch("/{graph_uid}")
async def update_graph(graph_uid: str, body: GraphBody, user_id: int = Depends(_user)):
    try:
        return node_graph_service.update_graph(_sid(user_id), graph_uid, body.model_dump(exclude_unset=True))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{graph_uid}")
async def delete_graph(graph_uid: str, user_id: int = Depends(_user)):
    try:
        node_graph_service.delete_graph(_sid(user_id), graph_uid)
        return {"ok": True}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc
