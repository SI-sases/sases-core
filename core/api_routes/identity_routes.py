"""Optional user-device identity API.

Existing password login stays the default. These routes add device enrollment
and one-time challenge login for future HZ-independent authentication.
"""
import hashlib

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core.api_routes.auth_routes import get_current_user
from core.auth_service import ensure_sases_id, get_user_by_id
from core.db import db_cursor
from core.security import create_access_token
from core.services import user_identity_service as identity

router = APIRouter(prefix="/identity", tags=["identity"])


class DeviceRegisterRequest(BaseModel):
    device_id: str | None = None
    public_key: str
    label: str = ""


class DeviceChallengeRequest(BaseModel):
    device_id: str


class DeviceVerifyRequest(BaseModel):
    device_id: str
    challenge: str
    signature: str


@router.post("/devices")
def register_device(body: DeviceRegisterRequest, user=Depends(get_current_user)):
    try:
        device = identity.register_device(
            int(user["id"]), body.public_key, body.device_id, body.label
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"device": device}


@router.get("/devices")
def list_devices(user=Depends(get_current_user)):
    return {"devices": identity.list_devices(int(user["id"]))}


@router.delete("/devices/{device_id}")
def revoke_device(device_id: str, user=Depends(get_current_user)):
    if not identity.revoke_device(int(user["id"]), device_id):
        raise HTTPException(status_code=404, detail="device not found or revoked")
    return {"ok": True}


@router.post("/challenge")
def create_challenge(body: DeviceChallengeRequest):
    try:
        return identity.create_challenge(body.device_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _ensure_local_user_by_sases_id(sases_id: str):
    """Create a device-key-only shadow user when a node has no local row."""
    sases_id = str(sases_id or "").strip()
    if not sases_id:
        return None
    with db_cursor(commit=True) as cur:
        cur.execute(
            "SELECT id, username, sases_id, credits FROM users WHERE sases_id=?",
            (sases_id,),
        )
        row = cur.fetchone()
        if not row:
            suffix = hashlib.sha256(sases_id.encode("utf-8")).hexdigest()[:12]
            username = "device_" + suffix
            cur.execute(
                "INSERT OR IGNORE INTO users(username,password_hash,sases_id,credits) "
                "VALUES(?, 'shadow', ?, 0)",
                (username, sases_id),
            )
            cur.execute(
                "SELECT id, username, sases_id, credits FROM users WHERE sases_id=?",
                (sases_id,),
            )
            row = cur.fetchone()
        if not row:
            return None
        return {
            "id": int(row["id"]),
            "username": row["username"],
            "sases_id": row["sases_id"] or sases_id,
            "credits": row["credits"],
        }


@router.post("/verify")
def verify_device(body: DeviceVerifyRequest):
    try:
        result = identity.consume_challenge(
            body.device_id, body.challenge, body.signature
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    user = None
    if int(result.get("user_id") or 0):
        user = get_user_by_id(int(result["user_id"]))
    if not user and result.get("sases_id"):
        user = _ensure_local_user_by_sases_id(str(result["sases_id"]))
    if not user:
        raise HTTPException(status_code=401, detail="user not found")
    sases_id = user.get("sases_id") or ensure_sases_id(int(user["id"]))
    return {
        "access_token": create_access_token(int(user["id"])),
        "token_type": "bearer",
        "user_id": int(user["id"]),
        "username": user.get("username"),
        "sases_id": sases_id,
    }
