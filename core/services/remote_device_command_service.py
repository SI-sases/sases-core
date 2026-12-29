"""Remote-B/local device command worker for HZ model execution.

The worker holds the HZ proof token in memory only. It polls HZ commands for
this node, executes only an explicit remote_model.chat action against the local
Ollama runtime, and returns the result. It never sends model weights to HZ.
"""
from __future__ import annotations

import json
import os
import threading
import time

import httpx

_pollers: dict[int, dict] = {}
_lock = threading.Lock()


def _ollama_messages(messages: list) -> list:
    normalized = []
    for message in messages or []:
        item = dict(message or {})
        calls = item.get("tool_calls")
        if isinstance(calls, list):
            fixed = []
            for call in calls:
                cc = dict(call or {})
                function = dict(cc.get("function") or {})
                arguments = function.get("arguments")
                if isinstance(arguments, str):
                    try:
                        function["arguments"] = json.loads(arguments)
                    except Exception:
                        pass
                cc["function"] = function
                fixed.append(cc)
            item["tool_calls"] = fixed
        normalized.append(item)
    return normalized


def _ollama_message(model: str, payload: dict) -> dict:
    url = (os.environ.get("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        messages = [{"role": "user", "content": str(payload.get("prompt") or "")}]
    messages = _ollama_messages(messages)
    request = {"model": model, "messages": messages, "stream": False}
    if payload.get("tools"):
        request["tools"] = payload["tools"]
    response = httpx.post(url + "/api/chat", json=request, trust_env=False, timeout=180)
    if response.status_code != 200:
        raise RuntimeError(f"ollama chat -> {response.status_code}: {response.text[:200]}")
    data = response.json()
    message = data.get("message") or {}
    if not message:
        message = {"role": "assistant", "content": data.get("response") or ""}
    return message


def _ollama_chat(model: str, prompt: str) -> str:
    message = _ollama_message(model, {"prompt": prompt})
    content = message.get("content") or ""
    if not content:
        raise RuntimeError("ollama returned empty content")
    return str(content)


def _run_local_agent(local_user_id: int, prompt: str) -> str:
    """Execute an authorised desktop task through the local full SASES agent."""
    from ..security import create_access_token
    local_base = (os.environ.get("SASES_LOCAL_BASE") or "http://127.0.0.1:8001").rstrip("/")
    token = create_access_token(int(local_user_id))
    response = httpx.post(
        local_base + "/messages/send",
        headers={"Authorization": "Bearer " + token},
        json={"content": str(prompt or "")},
        trust_env=False, timeout=600,
    )
    if response.status_code != 200:
        raise RuntimeError(f"local agent -> {response.status_code}: {response.text[:300]}")
    data = response.json() or {}
    reply = str(data.get("assistant_reply") or data.get("markdown") or "")
    if not reply:
        raise RuntimeError("local agent returned empty reply")
    return reply


def _execute_command(base: str, token: str, device_id: str, command: dict,
                     local_user_id: int = 0) -> None:
    content = str(command.get("content") or "")
    try:
        payload = json.loads(content)
    except Exception:
        return
    action = str(payload.get("action") or "") if isinstance(payload, dict) else ""
    if action not in ("remote_model.chat", "agent.task"):
        return
    command_id = int(command.get("id") or 0)
    if not command_id:
        return
    headers = {"Authorization": "Bearer " + token}
    claimed = httpx.post(
        base + f"/devices/commands/{command_id}/claim",
        headers=headers, params={"device_id": device_id},
        trust_env=False, timeout=15,
    )
    if claimed.status_code != 200 or not (claimed.json() or {}).get("ok"):
        return
    try:
        if action == "agent.task":
            prompt = str(payload.get("text") or payload.get("prompt") or "")
            result = _run_local_agent(local_user_id, prompt)
        else:
            model = str(payload.get("model") or "")
            if payload.get("messages") or payload.get("tools"):
                message = _ollama_message(model, payload)
                result = json.dumps(message, ensure_ascii=False)
            else:
                result = _ollama_chat(model, str(payload.get("prompt") or ""))
        status = "completed"
    except Exception as exc:
        result = str(exc)[:4000]
        status = "failed"
    try:
        httpx.post(
            base + f"/devices/commands/{command_id}/result",
            headers=headers,
            json={"status": status, "result": result[:8000]},
            trust_env=False, timeout=30,
        )
    except Exception:
        pass


def _poll_loop(local_user_id: int, state: dict) -> None:
    while True:
        time.sleep(float(state.get("interval") or 5))
        with _lock:
            token = str(state.get("hub_token") or "")
            base = str(state.get("hub_base") or "").rstrip("/")
            device_id = str(state.get("device_id") or "")
        if not token or not base or not device_id:
            continue
        try:
            response = httpx.get(
                base + "/devices/commands",
                headers={"Authorization": "Bearer " + token},
                params={"target_device": device_id, "status": "pending"},
                trust_env=False, timeout=15,
            )
            if response.status_code == 401:
                with _lock:
                    state["active"] = False
                return
            if response.status_code != 200:
                continue
            for command in (response.json() or {}).get("commands") or []:
                _execute_command(base, token, device_id, command, local_user_id=local_user_id)
        except Exception:
            pass


def start_poller(local_user_id: int, hub_token: str, hub_base: str, device_id: str,
                 interval: int | None = None) -> dict:
    if os.environ.get("SASES_REMOTE_COMMAND_POLL", "1") == "0":
        return {"active": False}
    if not device_id:
        return {"active": False}
    interval = max(1, int(interval or os.environ.get("SASES_REMOTE_COMMAND_POLL_INTERVAL", "5")))
    key = int(local_user_id)
    with _lock:
        existing = _pollers.get(key)
        if existing and existing.get("_thread") and existing["_thread"].is_alive():
            existing["hub_token"] = hub_token
            existing["hub_base"] = hub_base.rstrip("/")
            existing["device_id"] = device_id
            existing["interval"] = interval
            return {"active": True, "device_id": device_id, "interval": interval}
        state = {"hub_token": hub_token, "hub_base": hub_base.rstrip("/"),
                 "device_id": device_id, "interval": interval, "active": True}
        thread = threading.Thread(target=_poll_loop, args=(key, state),
                                  name=f"remote-command-{key}", daemon=True)
        state["_thread"] = thread
        _pollers[key] = state
        thread.start()
        return {"active": True, "device_id": device_id, "interval": interval}
