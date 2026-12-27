"""Encrypted message envelope API; leader-independent server storage."""
import os

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from core.api_routes.auth_routes import get_current_user
from core.services import message_envelope_service as envelopes

router = APIRouter(prefix="/messages", tags=["message-envelopes"])


class EnvelopeCreate(BaseModel):
    message_id: str
    sender_device_id: str
    recipient_sases_id: str
    ciphertext: str
    signature: str
    created_at: str | None = None
    expires_at: str | None = None


class EnvelopeReplica(EnvelopeCreate):
    sender_sases_id: str
    home_nodes: list[str] = []


@router.post("/envelopes")
def store_envelope(body: EnvelopeCreate, user=Depends(get_current_user)):
    sases_id = str(user.get("sases_id") or "")
    if not sases_id:
        raise HTTPException(status_code=400, detail="sender has no sases_id")
    try:
        result = envelopes.store_envelope(
            sases_id,
            body.sender_device_id,
            body.recipient_sases_id,
            body.ciphertext,
            body.message_id,
            body.signature,
            body.created_at,
            body.expires_at,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"envelope": result}


@router.post("/envelopes/replicate")
def replicate_envelope(body: EnvelopeReplica, authorization: str = Header("")):
    expected = os.environ.get("HIVE_TOKEN", "")
    if expected and authorization != "Bearer " + expected:
        raise HTTPException(status_code=401, detail="invalid hive token")
    try:
        result = envelopes.store_envelope(
            body.sender_sases_id,
            body.sender_device_id,
            body.recipient_sases_id,
            body.ciphertext,
            body.message_id,
            body.signature,
            body.created_at,
            body.expires_at,
            enqueue_replication=False,
            home_nodes=body.home_nodes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"envelope": result}


@router.get("/envelopes")
def list_envelopes(limit: int = 100, include_acked: bool = False, user=Depends(get_current_user)):
    sases_id = str(user.get("sases_id") or "")
    if not sases_id:
        raise HTTPException(status_code=400, detail="recipient has no sases_id")
    return {
        "envelopes": envelopes.list_envelopes(sases_id, limit, include_acked)
    }


@router.post("/envelopes/{message_id}/ack")
def ack_envelope(message_id: str, user=Depends(get_current_user)):
    sases_id = str(user.get("sases_id") or "")
    if not sases_id:
        raise HTTPException(status_code=400, detail="recipient has no sases_id")
    if not envelopes.ack_envelope(sases_id, message_id):
        raise HTTPException(status_code=404, detail="envelope not found or already acked")
    return {"ok": True}
