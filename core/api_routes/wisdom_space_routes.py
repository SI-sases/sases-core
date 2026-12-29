# core/api_routes/wisdom_space_routes.py
import asyncio
import hmac
import json
import os
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError

from ..auth_service import SECRET_KEY
from ..services import node_workspace_service, wisdom_snapshot_service, wisdom_space_service
from ..feature_flags import wisdom_enabled

router = APIRouter(prefix="/wisdom-space", tags=["wisdom-space"])
security = HTTPBearer()


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = int(payload.get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")
    return user_id


@router.get("/nodes")
async def get_nodes(user_id: int = Depends(get_current_user)):
    if not wisdom_enabled():
        raise HTTPException(status_code=404, detail="wisdom space is temporarily closed")
    nodes = wisdom_space_service.get_nodes(user_id)
    return {"nodes": nodes}


def _user_sases_id(user_id: int) -> str:
    from ..db import db_cursor
    with db_cursor() as cur:
        row = cur.execute("SELECT sases_id FROM users WHERE id=?", (int(user_id),)).fetchone()
    return str(row["sases_id"] or "") if row else ""


@router.get("/explorers")
async def get_explorers(user_id: int = Depends(get_current_user)):
    if not wisdom_enabled():
        return {"explorers": []}
    return {"explorers": node_workspace_service.explorers(_user_sases_id(user_id))}


@router.get("/recommend")
async def get_recommendations(user_id: int = Depends(get_current_user)):
    if not wisdom_enabled():
        return {"items": []}
    return {"items": node_workspace_service.recommend(_user_sases_id(user_id))}


@router.get("/users/{sases_id}")
async def get_user_space(sases_id: str, user_id: int = Depends(get_current_user)):
    if not wisdom_enabled():
        return {"profile": {}, "nodes": []}
    return node_workspace_service.user_space(sases_id, _user_sases_id(user_id))


@router.get("/snapshot/export")
async def export_snapshot(user_id: int = Depends(get_current_user)):
    from ..db import db_cursor
    with db_cursor() as cur:
        row = cur.execute("SELECT sases_id FROM users WHERE id=?", (int(user_id),)).fetchone()
    sid = str(row["sases_id"] or "") if row else ""
    if not sid:
        raise HTTPException(status_code=400, detail="user has no sases_id")
    try:
        return wisdom_snapshot_service.export_snapshot(sid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _sync_config(name: str) -> str:
    value = str(os.environ.get(name, "") or "").strip()
    if value:
        return value
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "client_config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return ""
    if name == "SASES_WISDOM_SYNC_TOKEN":
        return str(data.get("wisdom_sync_token") or "").strip()
    if name == "SASES_WISDOM_SYNC_OWNER":
        return str(data.get("wisdom_sync_owner") or "").strip()
    return ""


@router.get("/snapshot/events")
async def sync_snapshot_events(
    owner: str = "",
    after: int = 0,
    wait_seconds: int = 0,
    x_sases_wisdom_sync_token: str = Header("", alias="X-SASES-Wisdom-Sync-Token"),
):
    expected = _sync_config("SASES_WISDOM_SYNC_TOKEN")
    if not expected or not hmac.compare_digest(str(x_sases_wisdom_sync_token or ""), expected):
        raise HTTPException(status_code=403, detail="invalid wisdom sync token")
    sid = str(owner or _sync_config("SASES_WISDOM_SYNC_OWNER") or "").strip()
    if not sid:
        raise HTTPException(status_code=400, detail="owner/sases_id required")
    deadline = time.monotonic() + max(0.0, min(25.0, float(wait_seconds or 0)))
    while True:
        try:
            snapshot = wisdom_snapshot_service.export_snapshot(sid)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        wisdom_snapshot_service.record_snapshot_event(sid, snapshot)
        events = wisdom_snapshot_service.list_snapshot_events(sid, after)
        if events:
            return {"events": events, "cursor": max(int(e["cursor"]) for e in events)}
        if time.monotonic() >= deadline:
            return {"events": [], "cursor": int(after or 0)}
        await asyncio.sleep(1)


@router.post("/snapshot/peer")
async def register_snapshot_peer(
    body: dict,
    x_sases_wisdom_sync_token: str = Header("", alias="X-SASES-Wisdom-Sync-Token"),
):
    from ..services import wisdom_push_service

    expected = _sync_config("SASES_WISDOM_SYNC_TOKEN")
    if not expected or not hmac.compare_digest(str(x_sases_wisdom_sync_token or ""), expected):
        raise HTTPException(status_code=403, detail="invalid wisdom sync token")
    owner = str((body or {}).get("owner_sases_id") or _sync_config("SASES_WISDOM_SYNC_OWNER") or "").strip()
    try:
        return wisdom_push_service.register_peer((body or {}).get("url") or "", owner)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/snapshot/peer/remove")
async def remove_snapshot_peer(
    body: dict,
    x_sases_wisdom_sync_token: str = Header("", alias="X-SASES-Wisdom-Sync-Token"),
):
    from ..services import wisdom_push_service

    expected = _sync_config("SASES_WISDOM_SYNC_TOKEN")
    if not expected or not hmac.compare_digest(str(x_sases_wisdom_sync_token or ""), expected):
        raise HTTPException(status_code=403, detail="invalid wisdom sync token")
    owner = str((body or {}).get("owner_sases_id") or _sync_config("SASES_WISDOM_SYNC_OWNER") or "").strip()
    return wisdom_push_service.remove_peer((body or {}).get("url") or "", owner)


@router.get("/snapshot/sync")
async def sync_snapshot(
    owner: str = "",
    wait_seconds: int = 0,
    if_none_match: str = Header("", alias="If-None-Match"),
    x_sases_wisdom_sync_token: str = Header("", alias="X-SASES-Wisdom-Sync-Token"),
):
    expected = _sync_config("SASES_WISDOM_SYNC_TOKEN")
    if not expected or not hmac.compare_digest(str(x_sases_wisdom_sync_token or ""), expected):
        raise HTTPException(status_code=403, detail="invalid wisdom sync token")
    sid = str(owner or _sync_config("SASES_WISDOM_SYNC_OWNER") or "").strip()
    if not sid:
        raise HTTPException(status_code=400, detail="owner/sases_id required")
    supplied = str(if_none_match or "").strip()
    deadline = time.monotonic() + max(0.0, min(25.0, float(wait_seconds or 0)))
    while True:
        try:
            snapshot = wisdom_snapshot_service.export_snapshot(sid)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        revision = str((snapshot.get("snapshot") or {}).get("revision") or "")
        etag = '"' + revision + '"'
        if not revision or supplied not in (revision, etag):
            return Response(
                content=json.dumps(snapshot, ensure_ascii=False),
                media_type="application/json; charset=utf-8",
                headers={"ETag": etag},
            )
        if time.monotonic() >= deadline:
            return Response(status_code=304, headers={"ETag": etag})
        await asyncio.sleep(1)


@router.post("/snapshot/push")
async def push_snapshot(body: dict, user_id: int = Depends(get_current_user)):
    """Phone -> HZ user-state entity push (graphs / scene_objects / node_assets).

    Only the JWT user's own sases_id is used as the target owner; any owner
    field supplied by the phone is ignored.
    """
    from ..db import db_cursor

    with db_cursor() as cur:
        row = cur.execute("SELECT sases_id FROM users WHERE id=?", (int(user_id),)).fetchone()
    sid = str(row["sases_id"] or "") if row else ""
    if not sid:
        raise HTTPException(status_code=400, detail="user has no sases_id")
    body = body if isinstance(body, dict) else {}
    device_id = str(body.get("device_id") or "").strip()
    entities = body.get("entities")
    try:
        return wisdom_snapshot_service.push_entities(sid, device_id, entities)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
