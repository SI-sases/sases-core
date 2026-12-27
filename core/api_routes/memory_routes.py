"""Memory API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel

from core.auth_service import SECRET_KEY
from core.db import db_cursor
from core.services import memory_service

router = APIRouter(prefix="/memory", tags=["memory"])
security = HTTPBearer(auto_error=False)


def _user(credentials: HTTPAuthorizationCredentials | None = Depends(security)) -> int:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=["HS256"])
        return int(payload.get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")


class MemoryBody(BaseModel):
    key: str
    value: str
    scope: str = "global"
    session_id: int | None = None
    device_id: str | None = None
    agent_id: str | None = None


@router.get("")
def list_memory(
    scope: str = Query("global"),
    session_id: int | None = Query(None),
    device_id: str | None = Query(None),
    agent_id: str | None = Query(None),
    user_id: int = Depends(_user),
):
    try:
        return {"entries": memory_service.list_memory(
            user_id, scope, session_id, device_id=device_id, agent_id=agent_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _with_created_at(user_id: int, rows: list[dict]) -> list[dict]:
    ids = [int(r.get("id") or 0) for r in rows if r.get("id")]
    if not ids:
        return rows
    marks = ",".join("?" for _ in ids)
    with db_cursor() as cur:
        cur.execute(
            f"SELECT id, created_at FROM safety_memory WHERE user_id=? AND id IN ({marks})",
            [int(user_id), *ids],
        )
        created = {int(r["id"]): r["created_at"] for r in cur.fetchall()}
    return [dict(r, created_at=created.get(int(r.get("id") or 0))) for r in rows]


@router.get("/type/{memory_type}")
def memory_by_type(
    memory_type: str,
    top_k: int = Query(20, ge=1, le=100),
    user_id: int = Depends(_user),
):
    rows = memory_service.recall_by_type(user_id, memory_type, top_k)
    return {"memories": _with_created_at(user_id, rows)}


class RecallBody(BaseModel):
    query: str = ""
    top_k: int = 5
    memory_type: str | None = None


@router.post("/recall")
def recall_memory(body: RecallBody, user_id: int = Depends(_user)):
    rows = memory_service.recall(
        user_id, body.query, top_k=max(1, min(int(body.top_k or 5), 100)),
        memory_type=body.memory_type,
    )
    return {"memories": _with_created_at(user_id, rows)}


class RememberBody(BaseModel):
    memory_type: str = "task_result"
    content: str
    importance: float = 0.5
    tags: str = ""
    task_id: str | None = None
    agent_id: str = ""


@router.post("/remember")
def remember_memory(body: RememberBody, user_id: int = Depends(_user)):
    memory_id = memory_service.remember(
        user_id, body.memory_type, body.content, task_id=body.task_id,
        importance=body.importance, tags=body.tags, agent_id=body.agent_id,
    )
    return {"ok": bool(memory_id), "id": memory_id}


@router.delete("/safety/{memory_id}")
def delete_safety_memory(memory_id: int, user_id: int = Depends(_user)):
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM safety_memory WHERE id=? AND user_id=?", (memory_id, user_id))
        if cur.rowcount <= 0:
            raise HTTPException(status_code=404, detail="memory not found")
    return {"ok": True}


@router.post("")
def set_memory(body: MemoryBody, user_id: int = Depends(_user)):
    try:
        return memory_service.set_memory(
            user_id, body.key, body.value, body.scope, body.session_id,
            device_id=body.device_id, agent_id=body.agent_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/{memory_id}")
def delete_memory(memory_id: int, user_id: int = Depends(_user)):
    if not memory_service.delete_memory(user_id, memory_id):
        raise HTTPException(status_code=404, detail="memory not found")
    return {"ok": True}
