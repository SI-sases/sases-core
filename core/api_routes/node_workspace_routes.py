"""Local node workspace endpoints."""
import io
import os
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError

from ..auth_service import SECRET_KEY
from ..db import db_cursor
from ..services import node_graph_service, node_workspace_service

router = APIRouter(prefix="/node-workspace", tags=["node-workspace"])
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


@router.get("/info")
async def info(user_id: int = Depends(_user)):
    return node_workspace_service.info(_sid(user_id))


@router.get("/system-node/{kind}")
async def system_node(kind: str):
    node_uid = node_workspace_service.get_system_node(kind)
    if not node_uid:
        raise HTTPException(status_code=404, detail="system node not configured")
    manifest = node_workspace_service.get_manifest(node_uid)
    if not manifest:
        raise HTTPException(status_code=404, detail="system node manifest unavailable")
    return {"kind": kind, "node_uid": node_uid, "manifest": manifest}


@router.get("/manifests")
async def list_manifests(user_id: int = Depends(_user)):
    return {"manifests": node_workspace_service.list_manifests(_sid(user_id))}


class PublishBody(BaseModel):
    visibility: str = "public"
    allowed_callers: list[str] = []
    node_kind: str = "user"
    stake_credits: float = 0.0
    price: float = 0.0
    idempotency_key: str = ""
    cover_url: str = ""
    discoverable: bool = True


class CoverBody(BaseModel):
    cover_url: str = ""


class InvokeBody(BaseModel):
    params: dict = {}


class ReviewBody(BaseModel):
    note: str = ""


@router.post("/invoke/{node_uid}")
async def invoke_node(node_uid: str, body: InvokeBody | None = None, user_id: int = Depends(_user)):
    try:
        return node_workspace_service.invoke_remote(node_uid, _sid(user_id), (body.params if body else {}))
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/invocation/{invocation_id}")
async def invocation(invocation_id: str, user_id: int = Depends(_user)):
    try:
        return node_workspace_service.invocation_status(invocation_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="invocation not found") from exc


@router.get("/availability/{node_uid}")
async def availability(node_uid: str, user_id: int = Depends(_user)):
    try:
        return node_workspace_service.availability(node_uid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="manifest not found") from exc


@router.post("/share/{node_uid}")
async def share_content(node_uid: str, request: Request, user_id: int = Depends(_user)):
    try:
        manifest = node_workspace_service.get_manifest(node_uid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="manifest not found") from exc
    if not manifest:
        raise HTTPException(status_code=404, detail="manifest not found")
    if str(manifest.get("visibility") or "public") != "public":
        raise HTTPException(status_code=403, detail="content is not public")
    base = (os.environ.get("SASES_PUBLIC_BASE_URL") or str(request.base_url)).rstrip("/")
    share_url = base + "/static/content_view.html?node_uid=" + quote(node_uid, safe="")
    return {"node_uid": node_uid, "share_url": share_url}


@router.get("/media/{node_uid}/{media_id}")
async def media(node_uid: str, media_id: str, token: str = ""):
    from fastapi.responses import FileResponse
    try:
        reader_sases_id = node_workspace_service.verify_media_token(token, node_uid, media_id)
        path, mime = node_workspace_service.resolve_media(node_uid, media_id, reader_sases_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="media not found") from exc
    return FileResponse(str(path), media_type=mime)
@router.get("/preview/{node_uid}/{media_id}")
async def preview(node_uid: str, media_id: str, token: str = ""):
    try:
        reader_sases_id = node_workspace_service.verify_media_token(token, node_uid, media_id)
        return node_workspace_service.preview_media(reader_sases_id, node_uid, media_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="media not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@router.get("/public-content/{node_uid}")
async def public_content(node_uid: str):
    try:
        return node_workspace_service.read_public_content(node_uid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="content unavailable") from exc


@router.get("/game-audio/{node_uid}")
async def public_game_audio(node_uid: str):
    try:
        published = node_workspace_service.read_public_content(node_uid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="content unavailable") from exc
    content = published.get("content") or {}
    if str(content.get("type") or "") != "game":
        raise HTTPException(status_code=404, detail="not a game node")
    audio = ((content.get("game") or {}).get("audio") or {})
    artifact_id = str(audio.get("artifact_id") or "")
    if not artifact_id:
        raise HTTPException(status_code=404, detail="game has no audio")
    from ..services import node_job_service
    art = node_job_service.get_artifact(artifact_id)
    if not art:
        raise HTTPException(status_code=404, detail="audio artifact missing")
    fmt = str(art.get("format") or audio.get("format") or "").lower()
    mime = {"wav": "audio/wav", "mp3": "audio/mpeg", "flac": "audio/flac",
            "ogg": "audio/ogg", "m4a": "audio/mp4", "aac": "audio/aac"}.get(fmt)
    if not mime:
        raise HTTPException(status_code=404, detail="unsupported audio format")
    path = Path(str(art.get("path") or "")).resolve()
    root = Path("data/artifacts").resolve()
    if not path.is_file() or root not in path.parents:
        raise HTTPException(status_code=404, detail="audio file unavailable")
    return FileResponse(str(path), media_type=mime, filename=path.name)


@router.get("/content/{node_uid}")
async def content(node_uid: str, user_id: int = Depends(_user)):
    try:
        return node_workspace_service.read_content(_sid(user_id), node_uid)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        if "manifest not found" in str(exc):
            raise HTTPException(status_code=404, detail="node not published or content unavailable") from exc
        raise HTTPException(status_code=410, detail="content graph unavailable") from exc


@router.get("/manifests/{node_uid}")
async def get_manifest(node_uid: str, user_id: int = Depends(_user)):
    m = node_workspace_service.get_manifest(node_uid)
    if not m:
        raise HTTPException(status_code=404, detail="manifest not found")
    return m


@router.get("/recommend")
async def recommend(user_id: int = Depends(_user)):
    return {"items": node_workspace_service.recommend(_sid(user_id))}


def _is_admin(request: Request, user_id: int) -> bool:
    admin = os.environ.get("SASES_ADMIN_TOKEN", "").strip()
    if admin and request.headers.get("X-SASES-Admin-Token", "") == admin:
        return True
    try:
        from ..auth_service import is_admin
        return bool(is_admin(user_id))
    except Exception:
        return False


@router.get("/content/{node_uid}/bundle")
async def content_bundle(node_uid: str, user_id: int = Depends(_user)):
    try:
        data = node_workspace_service.content_bundle(node_uid, _sid(user_id))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return StreamingResponse(io.BytesIO(data["bytes"]), media_type="application/zip",
                             headers={"Content-Disposition": 'attachment; filename="sases-content.zip"'})


@router.get("/reviews")
async def reviews(request: Request, status: str = "pending", user_id: int = Depends(_user)):
    if not _is_admin(request, user_id):
        raise HTTPException(status_code=403, detail="admin required")
    return {"reviews": node_workspace_service.list_reviews(status)}


@router.post("/reviews/{node_uid}/approve")
async def approve_review(node_uid: str, request: Request, body: ReviewBody | None = None, user_id: int = Depends(_user)):
    if not _is_admin(request, user_id):
        raise HTTPException(status_code=403, detail="admin required")
    try:
        return node_workspace_service.review_node(node_uid, "approve", _sid(user_id), body.note if body else "")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reviews/{node_uid}/reject")
async def reject_review(node_uid: str, request: Request, body: ReviewBody | None = None, user_id: int = Depends(_user)):
    if not _is_admin(request, user_id):
        raise HTTPException(status_code=403, detail="admin required")
    try:
        return node_workspace_service.review_node(node_uid, "reject", _sid(user_id), body.note if body else "")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/graphs/{graph_uid}/publish-preflight")
async def publish_preflight(graph_uid: str, user_id: int = Depends(_user)):
    sid = _sid(user_id)
    g = node_graph_service.get_graph(sid, graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    return node_workspace_service.publish_preflight(sid, graph_uid, g.get("graph") or {})


@router.post("/graphs/{graph_uid}/publish")
async def publish_graph(graph_uid: str, body: PublishBody | None = None, user_id: int = Depends(_user)):
    sid = _sid(user_id)
    g = node_graph_service.get_graph(sid, graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    try:
        return node_workspace_service.publish_graph(
            sid, graph_uid, g.get("graph") or {}, g.get("name") or "", int(g.get("version") or 1),
            (body.visibility if body else "public"), (body.allowed_callers if body else []),
            (body.node_kind if body else "user"), (body.stake_credits if body else 0.0),
            (body.price if body else 0.0), (body.idempotency_key if body else ""),
            cover_url=(body.cover_url if body else ""),
            discoverable=(body.discoverable if body else True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/graphs/{graph_uid}/cover")
async def set_cover(graph_uid: str, body: CoverBody, user_id: int = Depends(_user)):
    try:
        return node_workspace_service.set_cover(_sid(user_id), graph_uid, body.cover_url)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/graphs/{graph_uid}/unpublish")
async def unpublish_graph(graph_uid: str, user_id: int = Depends(_user)):
    try:
        return node_workspace_service.unpublish_graph(_sid(user_id), graph_uid)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/graphs/{graph_uid}/export")
async def export_graph(graph_uid: str, user_id: int = Depends(_user)):
    sid = _sid(user_id)
    g = node_graph_service.get_graph(sid, graph_uid)
    if not g:
        raise HTTPException(status_code=404, detail="graph not found")
    try:
        return node_workspace_service.save_graph(sid, graph_uid, g.get("graph") or {}, g.get("name") or "", int(g.get("version") or 1))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
