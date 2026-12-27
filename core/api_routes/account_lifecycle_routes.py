"""Account lifecycle endpoints for empty/test accounts."""
from __future__ import annotations

import hmac
import os

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from .auth_routes import get_current_user
from ..services import account_lifecycle_service

router = APIRouter(tags=["account-lifecycle"])


class DeleteBody(BaseModel):
    sases_id: str


def _require_hive(token: str) -> None:
    expected = os.environ.get("HIVE_TOKEN", "")
    if not expected or not hmac.compare_digest(str(token or ""), expected):
        raise HTTPException(status_code=401, detail="invalid hive token")


@router.delete("/auth/account")
def delete_own_empty_account(user=Depends(get_current_user)):
    try:
        local = account_lifecycle_service.delete_account_by_user_id(int(user["id"]))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    sases_id = str(user.get("sases_id") or local.get("sases_id") or "")

    peer_results = []
    pending = 0
    if local.get("deleted"):
        from core.config import HIVE_PEERS
        token = os.environ.get("HIVE_TOKEN", "")
        for peer in HIVE_PEERS:
            base = str(peer).rstrip("/")
            try:
                response = httpx.post(
                    base + "/hive/account/delete",
                    headers={"X-SASES-Hive-Token": token},
                    json={"sases_id": sases_id},
                    trust_env=False, timeout=15,
                )
                peer_results.append({
                    "peer": base,
                    "status": response.status_code,
                    "ok": response.status_code == 200,
                    "detail": response.text[:300],
                })
            except Exception as exc:
                peer_results.append({"peer": base, "status": 0, "ok": False,
                                     "detail": type(exc).__name__})
        pending = account_lifecycle_service.record_pending_deletes(sases_id, peer_results)
    return {"ok": True, "local": local, "peers": peer_results, "pending_peers": pending}


@router.post("/hive/account/delete/retry")
def retry_delete_peers(x_sases_hive_token: str = Header("")):
    _require_hive(x_sases_hive_token)
    return account_lifecycle_service.retry_pending_deletes()


@router.get("/hive/account/delete/outbox")
def delete_outbox(x_sases_hive_token: str = Header("")):
    _require_hive(x_sases_hive_token)
    from ..db import db_cursor
    with db_cursor() as cur:
        rows = [dict(r) for r in cur.execute(
            "SELECT id,sases_id,peer,status,attempts,last_error,created_at,updated_at "
            "FROM account_delete_outbox ORDER BY id DESC LIMIT 200"
        ).fetchall()]
    return {"items": rows, "pending": sum(1 for r in rows if r.get("status") == "pending")}


@router.post("/hive/account/delete")
def delete_peer_empty_account(body: DeleteBody,
                              x_sases_hive_token: str = Header("")):
    _require_hive(x_sases_hive_token)
    try:
        result = account_lifecycle_service.delete_empty_account_by_sases_id(body.sases_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result
