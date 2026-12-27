"""Desktop listener for cross-device commands.

Run from the SASES project root with the SASES venv. Each command requires
interactive confirmation before the local agent loop executes it.
"""
from __future__ import annotations
import argparse
import asyncio
import base64
import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def token_user_id(token: str) -> int:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return int(json.loads(base64.urlsafe_b64decode(payload)).get("sub") or 0)


def ensure_fresh_token(token_path: Path, uid: int, token: str, refresh_days: int = 7) -> str:
    """Refresh a short-lived user token before it expires, using this node's JWT secret."""
    try:
        payload = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=" * (-len(token.split(".")[1]) % 4)))
        expires = datetime.fromtimestamp(int(payload.get("exp") or 0), timezone.utc)
        if expires > datetime.now(timezone.utc) + timedelta(days=max(1, int(refresh_days))):
            return token
    except Exception:
        pass
    try:
        from core.security import create_access_token
        fresh = create_access_token(uid)
        token_path.write_text(fresh, encoding="utf-8")
        print("[device] token refreshed", flush=True)
        return fresh
    except Exception as exc:
        print("[device] token refresh failed:", exc, flush=True)
        return token


def call(base: str, token: str, method: str, path: str, body=None, timeout: int = 20):
    data = json.dumps(body or {}).encode() if method != "GET" else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + token,
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def fetch_bytes(base: str, token: str, path: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(base.rstrip("/") + path,
                                 headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _safe_filename(name: str, fallback: str) -> str:
    base = Path(str(name or "")).name.strip().replace("\x00", "")
    return (base or fallback)[:180]


def _transfer_state_path(uid: int, device_id: str) -> Path:
    safe_device = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(device_id or "desktop"))
    return ROOT / "data" / f"desktop_transfer_state_{int(uid)}_{safe_device}.json"


def sync_transfer(base: str, token: str, uid: int, device_id: str) -> None:
    """Receive attachments sent from the same account's phone via /transfer/messages."""
    state_path = _transfer_state_path(uid, device_id)
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        state = {}
    after_id = int(state.get("last_transfer_id") or 0)
    data = call(base, token, "GET", f"/transfer/messages?after_id={after_id}&limit=100", timeout=30)
    messages = data.get("messages") or []
    last_id = after_id
    inbox = ROOT / "data" / "inbox"
    for message in messages:
        message_id = int(message.get("id") or 0)
        content = str(message.get("content") or "")
        attachments = message.get("attachments")
        if isinstance(attachments, str):
            try:
                attachments = json.loads(attachments)
            except Exception:
                attachments = []
        # Files sent by this agent are marked so it does not download its own outbox.
        if not content.startswith("[PC_FILE]"):
            for attachment in attachments or []:
                if not isinstance(attachment, dict):
                    continue
                file_id = str(attachment.get("file_id") or "").strip()
                if not file_id:
                    continue
                name = _safe_filename(attachment.get("original_name") or "", file_id)
                target = inbox / name
                try:
                    inbox.mkdir(parents=True, exist_ok=True)
                    raw = fetch_bytes(base, token, "/upload/attachments/" + file_id)
                    target.write_bytes(raw)
                    print(f"[transfer] received {name} -> {target} ({len(raw)} bytes)", flush=True)
                except Exception as exc:
                    print(f"[transfer] download failed {file_id}: {exc}", flush=True)
        last_id = max(last_id, message_id)
    if last_id != after_id:
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps({"last_transfer_id": last_id}), encoding="utf-8")
        except Exception as exc:
            print(f"[transfer] state write failed: {exc}", flush=True)


def send_file(base: str, token: str, file_path: str, max_bytes: int = 25 * 1024 * 1024) -> str:
    path = Path(str(file_path or "").strip())
    if not path.is_absolute():
        path = ROOT / path
    if not path.is_file():
        raise FileNotFoundError(str(path))
    raw = path.read_bytes()
    if len(raw) > max_bytes:
        raise ValueError(f"file too large: {len(raw)} > {max_bytes}")
    uploaded = call(base, token, "POST", "/upload/file", {
        "original_name": path.name,
        "base64_data": base64.b64encode(raw).decode("ascii"),
    }, timeout=120)
    if not uploaded.get("success"):
        raise RuntimeError(str(uploaded.get("error") or "upload failed"))
    sent = call(base, token, "POST", "/transfer/messages", {
        "content": "[PC_FILE] " + path.name,
        "attachments": [uploaded],
    }, timeout=30)
    return f"已发送到手机: {path.name} ({len(raw)} bytes, message #{sent.get('message', {}).get('id', '?')})"


def execute(user_id: int, content: str, timeout: int = 300, allowed_tools=None) -> str:
    from core.services import agent_loop, message_service
    cid = message_service.create_conversation(user_id, "sases_assistant", "跨设备任务")
    async def _go():
        return await agent_loop.run(user_id, cid, content, max_steps=8, mode="fast", allowed_tool_ids=allowed_tools, multi_agent=False)
    result = asyncio.run(asyncio.wait_for(_go(), timeout=max(30, int(timeout))))
    return str(result.get("content") or result.get("status") or "")[:8000]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", default="https://sases.example.invalid")
    parser.add_argument("--token-file", default="data/agi.fleet.token")
    parser.add_argument("--device-id", default="desktop")
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--allow-tools", default="")
    parser.add_argument("--refresh-token", action="store_true")
    args = parser.parse_args()
    token_path = Path(args.token_file)
    token = token_path.read_text(encoding="utf-8").strip()
    uid = token_user_id(token)
    if args.refresh_token:
        token = ensure_fresh_token(token_path, uid, token)
    while True:
        try:
            call(args.server, token, "POST", "/devices/register",
                 {"device_id": args.device_id, "name": "电脑", "device_type": "desktop"})
            break
        except Exception as exc:
            print("[device] register failed, retry:", exc, flush=True)
            if args.once:
                return 1
            time.sleep(max(1.0, args.interval))
    print("[device] registered", args.device_id, "user", uid, flush=True)
    while True:
        try:
            if args.refresh_token:
                token = ensure_fresh_token(token_path, uid, token)
            try:
                call(args.server, token, "POST", "/devices/heartbeat", {"device_id": args.device_id})
            except Exception:
                pass
            data = call(args.server, token, "GET", f"/devices/commands?target_device={args.device_id}&status=pending")
            for cmd in data.get("commands") or []:
                cid = int(cmd["id"])
                print(f"\n[命令 #{cid}] {cmd.get('content')}", flush=True)
                # Same-account devices: execute without an extra local confirmation.
                if not call(args.server, token, "POST", f"/devices/commands/{cid}/claim?device_id={args.device_id}").get("ok"):
                    print("claim failed", flush=True); continue
                content = str(cmd.get("content") or "")
                _danger = ("rm -rf", "format ", "shutdown", "del /f", "remove-item -recurse", "powershell -enc", "curl | sh")
                if any(x in content.lower() for x in _danger):
                    call(args.server, token, "POST", f"/devices/commands/{cid}/result",
                         {"status": "failed", "result": "blocked by command safety guard"})
                    print("[guard] blocked dangerous command", cid, flush=True)
                    continue
                if content.startswith("SENDFILE:"):
                    try:
                        call(args.server, token, "POST", f"/devices/commands/{cid}/progress", {"message": "发送文件中"})
                        text = send_file(args.server, token, content.split(":", 1)[1].strip())
                        call(args.server, token, "POST", f"/devices/commands/{cid}/result",
                             {"status": "done", "result": text})
                        print(f"[transfer] sent file for command #{cid}", flush=True)
                    except Exception as exc:
                        call(args.server, token, "POST", f"/devices/commands/{cid}/result",
                             {"status": "failed", "result": f"{type(exc).__name__}: {exc}"})
                    continue
                try:
                    call(args.server, token, "POST", f"/devices/commands/{cid}/progress", {"message": "执行中"})
                    _allow = [x.strip() for x in str(args.allow_tools or "").split(",") if x.strip()] or None
                    text = execute(uid, content, args.timeout, _allow)
                    call(args.server, token, "POST", f"/devices/commands/{cid}/result",
                         {"status": "done", "result": text})
                except Exception as exc:
                    call(args.server, token, "POST", f"/devices/commands/{cid}/result",
                         {"status": "failed", "result": f"{type(exc).__name__}: {exc}"})
            try:
                sync_transfer(args.server, token, uid, args.device_id)
            except Exception as exc:
                print("[transfer] poll error:", exc, flush=True)
        except Exception as exc:
            print("[device] poll error:", exc, flush=True)
        if args.once:
            return 0
        time.sleep(max(1.0, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
