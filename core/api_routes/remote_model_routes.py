"""Remote device-scoped model execution through the HZ device command queue."""
from __future__ import annotations

import json
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .auth_routes import get_current_user
from ..db import db_cursor
from ..services import device_command_service, sync_service

router = APIRouter(prefix="/remote-models", tags=["remote-models"])
_REMOTE_COMMAND_LOCK = threading.Lock()
_TERMINAL_STATUSES = ("completed", "done", "failed", "cancelled")
_SUCCESS_STATUSES = ("completed", "done")


class ChatBody(BaseModel):
    device_id: str
    model: str
    prompt: str


def _uid(user) -> int:
    return int(user["id"] if isinstance(user, dict) else user)


def _validated(uid: int, device_id: str, model: str) -> None:
    devices = {str(d.get("device_id")): d for d in device_command_service.list_devices(uid)}
    device = devices.get(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="target device not found")
    if not device.get("online"):
        raise HTTPException(status_code=409, detail="target device offline")
    allowed = set()
    for item in (sync_service.effective(uid) or {}).get("items", []):
        if item.get("collection") != "models" or item.get("device_id") != device_id:
            continue
        payload = item.get("payload") or {}
        if payload.get("model_type") == "local" and payload.get("model_name"):
            allowed.add(str(payload["model_name"]))
    if model not in allowed:
        raise HTTPException(status_code=404, detail="model is not registered for target device")


def _active_remote(uid: int, device_id: str):
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT id,content,status FROM device_commands WHERE user_id=? AND target_device=? "
            "AND status IN ('pending','running') ORDER BY id DESC LIMIT 50",
            (int(uid), device_id),
        ).fetchall()
    for command in rows:
        command = dict(command)
        try:
            payload = json.loads(str(command.get("content") or ""))
        except Exception:
            continue
        if isinstance(payload, dict) and payload.get("action") == "remote_model.chat":
            return command
    return None


def _run_remote(uid: int, device_id: str, model: str, prompt: str = "",
                messages=None, tools=None) -> dict:
    if not device_id or not model or (not prompt and not messages):
        raise HTTPException(status_code=400, detail="device_id, model and prompt required")
    if len(prompt) > 8000:
        raise HTTPException(status_code=400, detail="prompt too long")
    _validated(uid, device_id, model)
    command = {"action": "remote_model.chat", "model": model}
    if messages:
        command["messages"] = messages
    else:
        command["prompt"] = prompt
    if tools:
        command["tools"] = tools
    content = json.dumps(command, ensure_ascii=False)
    with _REMOTE_COMMAND_LOCK:
        active = _active_remote(uid, device_id)
        if active:
            raise HTTPException(status_code=429,
                                detail=f"remote model busy: command {active.get('id')} is active")
        item = device_command_service.add_command(uid, device_id, content, source_device="hz-remote-model")
    command_id = int(item.get("id") or 0)
    deadline = time.time() + 90
    while time.time() < deadline:
        for command in device_command_service.list_commands(uid, device_id):
            if int(command.get("id") or 0) == command_id and command.get("status") in _TERMINAL_STATUSES:
                device_command_service.scrub_command(uid, command_id)
                return {"ok": command.get("status") in _SUCCESS_STATUSES, "status": command.get("status"),
                        "device_id": device_id, "model": model, "command_id": command_id,
                        "result": command.get("result") or ""}
        time.sleep(1)
    current = device_command_service.get_command(uid, command_id)
    if current and current.get("status") in _TERMINAL_STATUSES:
        device_command_service.scrub_command(uid, command_id)
        return {"ok": current.get("status") in _SUCCESS_STATUSES, "status": current.get("status"),
                "device_id": device_id, "model": model, "command_id": command_id,
                "result": current.get("result") or ""}
    device_command_service.cancel(uid, command_id)
    device_command_service.scrub_command(uid, command_id)
    return {"ok": False, "status": "timeout", "device_id": device_id, "model": model,
            "command_id": command_id, "result": ""}


@router.post("/chat")
def remote_chat(body: ChatBody, user=Depends(get_current_user)):
    uid = _uid(user)
    result = _run_remote(uid, (body.device_id or "").strip(), (body.model or "").strip(),
                         (body.prompt or "").strip())
    return result


def _prompt_from_messages(messages) -> str:
    parts = []
    for message in messages or []:
        role = str((message or {}).get("role") or "user")
        content = (message or {}).get("content")
        if isinstance(content, list):
            content = " ".join(str((x or {}).get("text") or "") for x in content if isinstance(x, dict))
        parts.append(f"{role}: {content or ''}")
    return "\n".join(parts)[-8000:]


def _assistant_message(result: str) -> dict:
    try:
        message = json.loads(result)
    except Exception:
        message = None
    if not isinstance(message, dict):
        return {"role": "assistant", "content": str(result or "")}
    out = {"role": "assistant", "content": message.get("content") or ""}
    tool_calls = []
    for index, call in enumerate(message.get("tool_calls") or []):
        function = (call or {}).get("function") or {}
        arguments = function.get("arguments")
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments or {}, ensure_ascii=False)
        tool_calls.append({
            "id": (call or {}).get("id") or f"call_remote_{index}",
            "type": "function",
            "function": {"name": function.get("name") or "", "arguments": arguments},
        })
    if tool_calls:
        out["tool_calls"] = tool_calls
    return out


@router.post("/cancel/{command_id}")
def cancel_remote_chat(command_id: int, user=Depends(get_current_user)):
    uid = _uid(user)
    target = device_command_service.get_command(uid, int(command_id))
    if not target:
        raise HTTPException(status_code=404, detail="command not found")
    try:
        payload = json.loads(str(target.get("content") or ""))
    except Exception:
        payload = {}
    if not isinstance(payload, dict) or payload.get("action") != "remote_model.chat":
        raise HTTPException(status_code=400, detail="not a remote model command")
    ok = device_command_service.cancel(uid, int(command_id))
    if ok:
        device_command_service.scrub_command(uid, int(command_id))
    return {"ok": ok, "command_id": int(command_id)}


@router.post("/v1/chat/completions")
def openai_compatible_chat(body: dict, request: Request):
    # Only HZ's own model runtime calls this unauthenticated local bridge.
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(status_code=403, detail="local access only")
    model_ref = str(body.get("model") or "")
    parts = model_ref.split(":", 3)
    if len(parts) != 4 or parts[0] != "remote":
        raise HTTPException(status_code=400, detail="invalid remote model reference")
    try:
        uid = int(parts[1])
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid remote model reference")
    device_id, model = parts[2], parts[3]
    messages = body.get("messages") or []
    prompt = _prompt_from_messages(messages)
    result = _run_remote(uid, device_id, model, prompt, messages=messages, tools=body.get("tools"))
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=f"remote model {result.get('status')}")
    message = _assistant_message(str(result.get("result") or ""))
    content = str(message.get("content") or "")
    finish_reason = "tool_calls" if message.get("tool_calls") else "stop"
    return {
        "id": f"chatcmpl-remote-{result.get('command_id')}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model_ref,
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": max(1, len(prompt) // 4),
                  "completion_tokens": max(1, len(content) // 4),
                  "total_tokens": max(1, len(prompt) // 4) + max(1, len(content) // 4)},
    }
