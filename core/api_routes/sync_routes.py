"""Multi-device sync API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .auth_routes import get_current_user
from ..services import sync_service

router = APIRouter(prefix="/sync", tags=["sync"])


class PushBody(BaseModel):
    device_id: str
    changes: list[dict] = []


class CursorBody(BaseModel):
    device_id: str
    revision: int = 0


def _uid(user) -> int:
    return int(user["id"] if isinstance(user, dict) else user)


def _project_remote_models(user_id: int) -> None:
    try:
        from ..services import remote_model_registry
        remote_model_registry.project_account(user_id)
    except Exception:
        pass


@router.get("/bootstrap")
def bootstrap(user=Depends(get_current_user)):
    result = sync_service.bootstrap(_uid(user))
    _project_remote_models(_uid(user))
    return result


@router.get("/changes")
def list_changes(
    since: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    user=Depends(get_current_user),
):
    return {"items": sync_service.changes(_uid(user), since, limit)}


@router.get("/effective")
def get_effective(user=Depends(get_current_user)):
    result = sync_service.effective(_uid(user))
    _project_remote_models(_uid(user))
    return result


@router.get("/snapshot")
def get_snapshot(
    collections: str = Query(""),
    user=Depends(get_current_user),
):
    names = [x.strip() for x in collections.split(",") if x.strip()] or None
    return {"items": sync_service.snapshot(_uid(user), names)}


@router.get("/status")
def get_status(device_id: str = Query(""), user=Depends(get_current_user)):
    return sync_service.status(_uid(user), device_id)


@router.post("/push")
def push(body: PushBody, user=Depends(get_current_user)):
    try:
        result = sync_service.push(_uid(user), body.device_id, body.changes)
        _project_remote_models(_uid(user))
        return result
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/cursor")
def set_cursor(body: CursorBody, user=Depends(get_current_user)):
    try:
        return sync_service.set_cursor(_uid(user), body.device_id, body.revision)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
