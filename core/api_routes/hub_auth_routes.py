"""Desktop login through the HZ account authority."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .auth_routes import get_current_user
from ..services import hub_auth_service, hub_sync_service

router = APIRouter(tags=["hub-auth"])


class HubLoginRequest(BaseModel):
    username: str
    password: str


class HubRegisterRequest(BaseModel):
    username: str
    password: str
    email: str = ""


class HubResetRequest(BaseModel):
    username: str
    email: str
    new_password: str


@router.post("/auth/hz-register")
def register_with_hub(body: HubRegisterRequest):
    try:
        return hub_auth_service.register_with_hub(body.username, body.password, body.email)
    except hub_auth_service.HubLoginError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/auth/hz-reset-password")
def reset_password_with_hub(body: HubResetRequest):
    try:
        return hub_auth_service.reset_password_with_hub(body.username, body.email, body.new_password)
    except hub_auth_service.HubLoginError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/auth/hz-login")
def login_with_hub(body: HubLoginRequest):
    try:
        return hub_auth_service.login_with_hub(body.username, body.password)
    except hub_auth_service.HubLoginError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/auth/hz-sync/status")
def hub_sync_status(user=Depends(get_current_user)):
    return hub_sync_service.watcher_status(int(user["id"]))
