"""Cross-device command API."""
from fastapi import APIRouter, Depends, HTTPException, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional
from jose import jwt, JWTError

from ..auth_service import SECRET_KEY
from ..services import device_command_service, node_identity_service

router = APIRouter(prefix="/devices", tags=["devices"])
security = HTTPBearer()


class DeviceBody(BaseModel):
    device_id: str
    name: str = ""
    device_type: str = "desktop"


class CommandBody(BaseModel):
    target_device: str
    content: str
    source_device: str = ""


class ControllerBody(BaseModel):
    name: str = "SASES Web Controller"


class HeartbeatBody(BaseModel):
    device_id: str


class ProgressBody(BaseModel):
    message: str = ""


class ResultBody(BaseModel):
    status: str = "done"
    result: str = ""


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=["HS256"])
        return int(payload.get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")


class RemoteModeBody(BaseModel):
    enabled: bool = False


@router.get("/remote-mode")
def get_remote_mode(user_id: int = Depends(get_current_user)):
    import json
    from pathlib import Path as _Path
    path = _Path(__file__).resolve().parents[2] / "client_config.json"
    cfg = {}
    try:
        cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    except Exception:
        cfg = {}
    return {"remote_enabled": bool(cfg.get("remote_enabled")), "role": cfg.get("role") or "local"}


@router.post("/remote-mode")
def remote_mode(body: RemoteModeBody, user_id: int = Depends(get_current_user)):
    import json
    from pathlib import Path as _Path
    root = _Path(__file__).resolve().parents[2]
    path = root / "client_config.json"
    try:
        cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    except Exception:
        cfg = {}
    cfg["remote_enabled"] = bool(body.enabled)
    cfg["role"] = "remote" if body.enabled else "local"
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    started = False
    if body.enabled:
        try:
            import subprocess
            import sys
            root = _Path(__file__).resolve().parents[2]
            pythonw = root / "python-embed" / "pythonw.exe"
            exe = str(pythonw) if pythonw.exists() else sys.executable
            subprocess.Popen([exe, str(root / "scripts" / "link_agent.py")], cwd=str(root),
                             creationflags=0x08000000, close_fds=True)
            started = True
        except Exception:
            started = False
    return {"ok": True, "remote_enabled": bool(body.enabled),
            "role": cfg["role"], "agent_started": started}


@router.get("/identity")
def identity(user_id: int = Depends(get_current_user)):
    from pathlib import Path as _Path
    root = _Path(__file__).resolve().parents[2]
    return node_identity_service.ensure_identity(root)


@router.post("/register")
def register(body: DeviceBody, user_id: int = Depends(get_current_user)):
    return device_command_service.register(user_id, body.device_id, body.name, body.device_type)


@router.post("/heartbeat")
def heartbeat(body: HeartbeatBody, user_id: int = Depends(get_current_user)):
    return device_command_service.heartbeat(user_id, body.device_id)


@router.get("")
def list_devices(user_id: int = Depends(get_current_user)):
    return {"devices": device_command_service.list_devices(user_id)}


@router.delete("/{device_id}")
def delete_device(device_id: str, user_id: int = Depends(get_current_user)):
    return {"ok": device_command_service.delete_device(user_id, device_id),
            "device_id": device_id}


@router.post("/controllers")
def register_controller(body: ControllerBody, user_id: int = Depends(get_current_user)):
    return device_command_service.register_controller(user_id, body.name)


@router.get("/controllers")
def list_controllers(user_id: int = Depends(get_current_user)):
    return {"controllers": device_command_service.list_controllers(user_id)}


@router.post("/controllers/{controller_id}/revoke")
def revoke_controller(controller_id: str, user_id: int = Depends(get_current_user)):
    return {"ok": device_command_service.revoke_controller(user_id, controller_id)}


@router.post("/commands")
async def add_command(
    body: CommandBody,
    user_id: int = Depends(get_current_user),
    controller_token: str | None = Header(default=None, alias="X-SASES-Controller-Token"),
):
    content = str(body.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="content required")
    controller = device_command_service.verify_controller(user_id, controller_token)
    if not controller:
        raise HTTPException(status_code=403, detail="controller authentication required")
    controller_id = controller["controller_id"]
    item = device_command_service.add_command(
        user_id, body.target_device, content, "controller:" + controller_id, controller_id
    )
    try:
        from .ws_routes import broadcast_to_user
        await broadcast_to_user(user_id, {"type": "device_command", "command": item})
    except Exception:
        pass
    return {"status": "queued", "command": item}


@router.get("/commands")
def list_commands(target_device: str = "", status: str = "", user_id: int = Depends(get_current_user)):
    return {"commands": device_command_service.list_commands(user_id, target_device, status)}


@router.post("/commands/{command_id}/claim")
def claim(command_id: int, device_id: str, user_id: int = Depends(get_current_user)):
    ok = device_command_service.claim(user_id, command_id, device_id)
    return {"ok": ok}


@router.post("/commands/{command_id}/progress")
def progress(command_id: int, body: ProgressBody, user_id: int = Depends(get_current_user)):
    return {"ok": device_command_service.set_progress(user_id, command_id, body.message)}


@router.get("/commands/{command_id}/events")
def events(command_id: int, user_id: int = Depends(get_current_user)):
    return {"events": device_command_service.list_events(user_id, command_id)}


@router.post("/commands/{command_id}/cancel")
def cancel(command_id: int, user_id: int = Depends(get_current_user)):
    return {"ok": device_command_service.cancel(user_id, command_id)}


@router.post("/commands/{command_id}/result")
def result(command_id: int, body: ResultBody, user_id: int = Depends(get_current_user)):
    ok = device_command_service.finish(user_id, command_id, body.status, body.result)
    return {"ok": ok}


@router.post("/commands/{command_id}/execute")
async def execute(command_id: int, user_id: int = Depends(get_current_user)):
    """Execute one queued desktop command through the existing agent loop."""
    commands = device_command_service.list_commands(user_id, "desktop")
    target = next((c for c in commands if int(c.get("id") or 0) == int(command_id)), None)
    if not target:
        raise HTTPException(status_code=404, detail="command not found")
    if not device_command_service.claim(user_id, command_id, "desktop"):
        raise HTTPException(status_code=409, detail="command already claimed or not pending")
    try:
        import asyncio
        from ..services import work_service
        from ..services.agent_loop import run as agent_run
        conversation_id = work_service.create_conversation_if_needed(user_id, None)
        work_service.insert_user_message(conversation_id, str(target.get("content") or ""))
        await asyncio.to_thread(
            device_command_service.set_progress, user_id, command_id, "running"
        )
        result = await agent_run(
            user_id, conversation_id, str(target.get("content") or ""),
            max_steps=8, supervisor_id="device_command",
        )
        status = "completed" if str(result.get("status") or "") in ("ok", "completed", "partial") else "failed"
        content = str(result.get("content") or result.get("error") or "")
        device_command_service.finish(user_id, command_id, status, content[:8000])
        return {"ok": status == "completed", "status": status, "result": content}
    except Exception as exc:
        device_command_service.finish(user_id, command_id, "failed", str(exc)[:4000])
        raise HTTPException(status_code=500, detail=str(exc)[:500])

class LinkPairBody(BaseModel):
    code: str
    hub_url: str = "https://vessel-goal-diamonds-blowing.trycloudflare.com"


@router.post("/link-pair")
def link_pair(body: LinkPairBody, user_id: int = Depends(get_current_user)):
    import json, urllib.request
    from pathlib import Path as _Path
    root = _Path(__file__).resolve().parents[2]
    ident = node_identity_service.ensure_identity(root)
    node_id = str(ident.get("node_id") or "")
    if not node_id:
        raise HTTPException(status_code=400, detail="node identity missing")
    req = urllib.request.Request(
        body.hub_url.rstrip("/") + "/link/pair/claim",
        data=json.dumps({"code": body.code, "node_id": node_id}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode())
    except urllib.error.HTTPError as e:
        raise HTTPException(status_code=400, detail=e.read().decode()[:300])
    token = str(data.get("token") or "")
    if not token:
        raise HTTPException(status_code=400, detail="no token returned")
    token_path = root / "data" / "link_hub.token"
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(token, encoding="utf-8")
    try:
        import subprocess, sys
        pythonw = root / "python-embed" / "pythonw.exe"
        exe = str(pythonw) if pythonw.exists() else sys.executable
        subprocess.Popen([exe, str(root / "scripts" / "link_agent.py")], cwd=str(root),
                         creationflags=0x08000000, close_fds=True)
    except Exception:
        pass
    return {"ok": True, "node_id": node_id}

