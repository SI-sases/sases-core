# -*- coding: utf-8 -*-
"""mobile_wait_for — 只读：轮询 mobile.get_ui，等待手机 UI 出现匹配节点。

约束：
- 只读，不执行点击/滑动/输入；只排队 mobile.get_ui 并读取设备回报。
- user_id 只来自 run_context（当前运行用户），不硬编码、不接受外部传入。
- 匹配条件：text / view_id / content_description 至少给一个；多个条件同时给出时
  要求同一节点同时满足（AND）。
- 命中返回 found=True + node + command_id；超时返回 E_TIMEOUT。
- 统一识别 H5 回传状态：done/success 视为成功，error/failed 视为失败。
"""
import json
import time

COMMAND = "mobile.get_ui"
TARGET_DEVICE = "mobile"
DEFAULT_TIMEOUT = 8.0
DEFAULT_INTERVAL = 0.5
MIN_INTERVAL = 0.1
MAX_INTERVAL = 5.0
MAX_TIMEOUT = 30.0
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


def _parse_payload(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            return raw
    return raw


def _extract_nodes(data):
    """从 mobile.get_ui 回报中提取节点列表。

    兼容：直接数组 / {nodes:[...]} / {data:[...]} / {data:{nodes:[...]}} /
    {ok:true,data:[...]} / {result:[...]}。
    """
    if data is None:
        return []
    if isinstance(data, list):
        return [n for n in data if isinstance(n, dict)]
    if isinstance(data, dict):
        for key in ("nodes", "data", "result", "items"):
            if key in data:
                nodes = _extract_nodes(data.get(key))
                if nodes:
                    return nodes
        return []
    return []


def _node_field(node, *names):
    for n in names:
        v = node.get(n)
        if v is not None and str(v) != "":
            return str(v)
    return ""


def _match_node(nodes, text, view_id, content_description):
    for node in nodes:
        if text:
            nv = _node_field(node, "text")
            if not nv or text not in nv:
                continue
        if view_id:
            nv = _node_field(node, "viewId", "view_id", "resource_id", "resourceId")
            if not nv or view_id not in nv:
                continue
        if content_description:
            nv = _node_field(node, "contentDescription", "content_description", "desc")
            if not nv or content_description not in nv:
                continue
        return node
    return None


def _queue_and_wait(user_id, dcs, timeout):
    """排队一次 mobile.get_ui 并等待设备回报。返回 (status, command_id, payload)。"""
    queued = dcs.add_command(user_id, TARGET_DEVICE, COMMAND, source_device="server")
    command_id = int(queued.get("id") or 0)
    if not command_id:
        return "queue_failed", 0, None

    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = _find_command(user_id, command_id)
        status = str((last or {}).get("status") or "").strip().lower()
        if status in SUCCESS_STATUSES or status in FAILED_STATUSES or status in CANCELLED_STATUSES:
            break
        time.sleep(POLL_INTERVAL)
    else:
        last = _find_command(user_id, command_id)

    status = str((last or {}).get("status") or "").strip().lower()
    return status, command_id, _parse_payload((last or {}).get("result"))


def run(params):
    params = params or {}
    user_id = _current_user_id()
    if not user_id:
        return {"success": False, "error_code": "E_NO_USER_CONTEXT",
                "error": "no current run user_id in run_context"}

    text = str(params.get("text") or "").strip()
    view_id = str(params.get("view_id") or "").strip()
    content_description = str(params.get("content_description") or "").strip()
    if not (text or view_id or content_description):
        return {"success": False, "error_code": "E_INVALID_PARAMS",
                "error": "at least one of text / view_id / content_description is required",
                "command": COMMAND, "target_device": TARGET_DEVICE}

    try:
        timeout = float(params.get("timeout", DEFAULT_TIMEOUT))
    except Exception:
        timeout = DEFAULT_TIMEOUT
    timeout = max(0.5, min(timeout, MAX_TIMEOUT))

    try:
        interval = float(params.get("interval", DEFAULT_INTERVAL))
    except Exception:
        interval = DEFAULT_INTERVAL
    interval = max(MIN_INTERVAL, min(interval, MAX_INTERVAL))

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

        deadline = time.time() + timeout
        attempts = 0
        last_command_id = 0
        last_status = "unknown"
        last_error = ""

        while True:
            attempts += 1
            status, command_id, payload = _queue_and_wait(user_id, dcs, max(0.5, deadline - time.time()))
            last_command_id = command_id or last_command_id
            last_status = status or "unknown"

            if status == "queue_failed":
                return {"success": False, "error_code": "E_QUEUE_FAILED",
                        "error": "failed to queue command", "target_device": TARGET_DEVICE,
                        "command": COMMAND, "attempts": attempts}

            if status in SUCCESS_STATUSES:
                nodes = _extract_nodes(payload)
                node = _match_node(nodes, text, view_id, content_description)
                if node is not None:
                    return {"success": True, "found": True, "node": node,
                            "command_id": last_command_id, "command": COMMAND,
                            "target_device": TARGET_DEVICE, "status": status,
                            "attempts": attempts, "node_count": len(nodes)}
            elif status in FAILED_STATUSES:
                last_error = str(payload or "device reported failure")[:500]
            elif status in CANCELLED_STATUSES:
                return {"success": False, "error_code": "E_CANCELLED",
                        "error": "command cancelled", "command_id": last_command_id,
                        "command": COMMAND, "target_device": TARGET_DEVICE,
                        "attempts": attempts}

            remaining = deadline - time.time()
            if remaining <= 0:
                break
            time.sleep(min(interval, remaining))

        out = {"success": False, "error_code": "E_TIMEOUT",
               "error": "no matching mobile UI node within %.1fs" % timeout,
               "found": False, "command_id": last_command_id, "command": COMMAND,
               "target_device": TARGET_DEVICE, "status": last_status,
               "attempts": attempts,
               "criteria": {"text": text, "view_id": view_id,
                            "content_description": content_description}}
        if last_error:
            out["last_device_error"] = last_error
        return out
    except Exception as e:
        return {"success": False, "error_code": "E_UNKNOWN", "error": str(e)[:1000],
                "command": COMMAND, "target_device": TARGET_DEVICE}
