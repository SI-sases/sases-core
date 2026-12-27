# -*- coding: utf-8 -*-
"""mobile_scroll — 滚动手机节点：向 target_device=mobile 排队 mobile.scroll 并等待设备回报。

约束：
- 只读，不执行点击/滑动/输入。
- user_id 只来自 run_context（当前运行用户），不硬编码、不接受外部传入。
- 无在线手机 / 超时 / 设备回报失败 -> 结构化错误。
- 统一识别 H5 回传状态：done/success 视为成功，error/failed 视为失败。
"""
import json
import time

COMMAND = "mobile.scroll"
TARGET_DEVICE = "mobile"
DEFAULT_TIMEOUT = 8.0
POLL_INTERVAL = 0.25

SUCCESS_STATUSES = ("done", "success")
FAILED_STATUSES = ("failed", "error")
CANCELLED_STATUSES = ("cancelled", "canceled")

def _current_user_id():
    try:
        from core.services.run_context import get_current
        ctx = get_current() or {}
        uid = ctx.get("user_id")
        return int(uid) if uid else None
    except Exception:
        return None


def _online_mobile_devices(user_id):
    from core.services import device_command_service as dcs
    devices = dcs.list_devices(user_id) or []
    return [d for d in devices if str(d.get("device_type") or "") == TARGET_DEVICE and d.get("online")]


def _find_command(user_id, command_id):
    from core.services import device_command_service as dcs
    for c in dcs.list_commands(user_id, TARGET_DEVICE) or []:
        if int(c.get("id") or 0) == int(command_id):
            return c
    return None


def run(params):
    params = params or {}
    user_id = _current_user_id()
    if not user_id:
        return {"success": False, "error_code": "E_NO_USER_CONTEXT",
                "error": "no current run user_id in run_context"}

    try:
        timeout = float(params.get("timeout", DEFAULT_TIMEOUT))
    except Exception:
        timeout = DEFAULT_TIMEOUT
    timeout = max(0.5, min(timeout, 30.0))

    try:
        from core.services import device_command_service as dcs
    except Exception as e:
        return {"success": False, "error_code": "E_SERVICE_UNAVAILABLE",
                "error": "device_command_service unavailable: %s" % e}

    try:
        online = _online_mobile_devices(user_id)
        if not online:
            return {"success": False, "error_code": "E_NO_ONLINE_DEVICE",
                    "error": "no online mobile device for current user",
                    "target_device": TARGET_DEVICE, "command": COMMAND}

        tap_args = {}
        for key in ("view_id", "text", "content_description"):
            if params.get(key):
                tap_args[key] = str(params.get(key))
        if not tap_args:
            return {"success": False, "error_code": "E_INVALID_PARAMS",
                    "error": "view_id / text / content_description required"}
        direction = str(params.get("direction") or "").strip().lower()
        if direction not in ("forward", "backward"):
            return {"success": False, "error_code": "E_INVALID_PARAMS",
                    "error": "direction must be forward/backward"}
        tap_args["direction"] = direction
        content = json.dumps({"action": COMMAND, "args": tap_args}, ensure_ascii=False)
        queued = dcs.add_command(user_id, TARGET_DEVICE, content, source_device="server")
        command_id = int(queued.get("id") or 0)
        if not command_id:
            return {"success": False, "error_code": "E_QUEUE_FAILED",
                    "error": "failed to queue command", "target_device": TARGET_DEVICE}

        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = _find_command(user_id, command_id)
            status = str((last or {}).get("status") or "")
            if status in SUCCESS_STATUSES or status in FAILED_STATUSES or status in CANCELLED_STATUSES:
                break
            time.sleep(POLL_INTERVAL)
        else:
            last = _find_command(user_id, command_id)

        status = str((last or {}).get("status") or "")
        if status in SUCCESS_STATUSES:
            raw = (last or {}).get("result")
            payload = raw
            if isinstance(raw, str):
                try:
                    payload = json.loads(raw)
                except Exception:
                    payload = raw
            return {"success": True, "command_id": command_id, "command": COMMAND,
                    "target_device": TARGET_DEVICE, "status": status, "data": payload}

        if status in FAILED_STATUSES:
            return {"success": False, "error_code": "E_DEVICE_FAILED",
                    "error": str((last or {}).get("result") or "device reported failure")[:2000],
                    "command_id": command_id, "command": COMMAND, "target_device": TARGET_DEVICE}

        if status in CANCELLED_STATUSES:
            return {"success": False, "error_code": "E_CANCELLED",
                    "error": "command cancelled", "command_id": command_id,
                    "command": COMMAND, "target_device": TARGET_DEVICE}

        return {"success": False, "error_code": "E_TIMEOUT",
                "error": "no result from mobile device within %.1fs" % timeout,
                "command_id": command_id, "command": COMMAND,
                "target_device": TARGET_DEVICE, "status": status or "unknown"}
    except Exception as e:
        return {"success": False, "error_code": "E_UNKNOWN", "error": str(e)[:1000],
                "command": COMMAND, "target_device": TARGET_DEVICE}
