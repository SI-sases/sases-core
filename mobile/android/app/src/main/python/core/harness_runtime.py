"""Mobile harness runtime.

Only tools backed by the existing Android MobileControlBridge are registered.
No desktop tools, no synthetic success: every action delegates to the Java
bridge, which enforces its own authorization / sensitive-page checks.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
from pathlib import Path
from typing import Any, Dict, List

from core.harness_models import ToolDefinition, ToolInvokeResponse


def _param(kind: str, desc: str) -> dict:
    return {"type": kind, "desc": desc}


def _def(module_id: str, name: str, description: str, params: Dict[str, Any] | None = None) -> ToolDefinition:
    return ToolDefinition(
        module_id=module_id,
        name=name,
        description=description,
        capabilities=["mobile"],
        permissions=["accessibility"],
        version="1.0.0",
        node_type="mobile_bridge",
        params=params or {},
    )


_TOOLS = [
    _def("mobile_state", "手机状态", "读取手机无障碍/控制状态"),
    _def("mobile_snapshot", "手机界面快照", "读取当前无障碍 UI 快照"),
    _def("mobile_tap_node", "点击节点", "按 view_id/text/content_description 点击节点", {
        "view_id": _param("string", "节点 resource-id"),
        "text": _param("string", "节点文本"),
        "content_description": _param("string", "节点 contentDescription"),
    }),
    _def("mobile_set_text", "输入文本", "在匹配节点输入文本", {
        "view_id": _param("string", "节点 resource-id"),
        "text": _param("string", "节点文本"),
        "content_description": _param("string", "节点 contentDescription"),
        "value": _param("string", "要输入的文本"),
    }),
    _def("mobile_key", "按键", "执行 back/home/recents", {
        "key": _param("string", "back/home/recents"),
    }),
    _def("mobile_launch_app", "启动应用", "启动指定包名应用", {
        "package": _param("string", "Android 包名"),
    }),
    _def("mobile_scroll", "滚动节点", "滚动匹配节点", {
        "view_id": _param("string", "节点 resource-id"),
        "text": _param("string", "节点文本"),
        "content_description": _param("string", "节点 contentDescription"),
        "direction": _param("string", "forward/backward"),
    }),
    _def("mobile_long_press", "长按节点", "长按匹配节点", {
        "view_id": _param("string", "节点 resource-id"),
        "text": _param("string", "节点文本"),
        "content_description": _param("string", "节点 contentDescription"),
    }),
    _def("mobile_swipe", "滑动", "坐标滑动", {
        "x1": _param("int", "起点 x"), "y1": _param("int", "起点 y"),
        "x2": _param("int", "终点 x"), "y2": _param("int", "终点 y"),
        "duration": _param("int", "持续时间 ms"),
    }),
    _def("mobile_screenshot", "手机截图", "读取当前屏幕截图；需 MediaProjection 授权且不能是敏感页面"),
]


def _context():
    from java import jclass  # Chaquopy only
    ctx = jclass("android.app.ActivityThread").currentApplication()
    if ctx is None:
        raise RuntimeError("Android application context unavailable")
    return ctx


def _bridge():
    from java import jclass  # Chaquopy only
    return jclass("com.sases.mobile.SasesMobileControlBridge")(_context())


def _text(v) -> str:
    return str(v or "")


def _invoke_mobile(module_id: str, params: Dict[str, Any]) -> Any:
    bridge = _bridge()
    p = params or {}
    name = module_id.replace(".", "_")
    if name == "mobile_state":
        return json.loads(str(bridge.getAccessibilityStatus()))
    if name == "mobile_snapshot":
        return json.loads(str(bridge.getReadOnlyUiSnapshot()))
    if name == "mobile_tap_node":
        return json.loads(str(bridge.tapNode(_text(p.get("view_id") or p.get("viewId")),
                                               _text(p.get("text")),
                                               _text(p.get("content_description") or p.get("contentDescription")))))
    if name == "mobile_set_text":
        return json.loads(str(bridge.setTextNode(_text(p.get("view_id") or p.get("viewId")),
                                                 _text(p.get("text")),
                                                 _text(p.get("content_description") or p.get("contentDescription")),
                                                 _text(p.get("value")))))
    if name == "mobile_key":
        return json.loads(str(bridge.keyAction(_text(p.get("key")))))
    if name == "mobile_launch_app":
        return json.loads(str(bridge.launchApp(_text(p.get("package") or p.get("package_name")))))
    if name == "mobile_scroll":
        return json.loads(str(bridge.scrollNode(_text(p.get("view_id") or p.get("viewId")),
                                                _text(p.get("text")),
                                                _text(p.get("content_description") or p.get("contentDescription")),
                                                _text(p.get("direction")))))
    if name == "mobile_long_press":
        return json.loads(str(bridge.longPressNode(_text(p.get("view_id") or p.get("viewId")),
                                                   _text(p.get("text")),
                                                   _text(p.get("content_description") or p.get("contentDescription")))))
    if name == "mobile_swipe":
        return json.loads(str(bridge.swipe(
            int(p.get("x1") or 0), int(p.get("y1") or 0),
            int(p.get("x2") or 0), int(p.get("y2") or 0),
            int(p.get("duration") or 450),
        )))
    if name == "mobile_screenshot":
        data = json.loads(str(bridge.captureScreenshot()))
        if not data.get("ok"):
            return data
        raw = str(data.pop("image_base64", "") or "")
        try:
            binary = base64.b64decode(raw)
            root = Path(os.environ.get("SASES_UPLOAD_DIR") or "uploads")
            root.mkdir(parents=True, exist_ok=True)
            filename = "screenshot_" + secrets.token_hex(8) + ".png"
            (root / filename).write_bytes(binary)
            data.update({"url": "/uploads/" + filename, "file_id": filename,
                         "mime_type": "image/png", "size": len(binary)})
            return data
        except Exception as exc:
            return {"ok": False, "error_code": "E_SCREEN_CAPTURE_SAVE_FAILED",
                    "error": str(exc)[:200]}
    raise RuntimeError("mobile harness tool unknown: %s" % module_id)


class MobileHarnessRuntime:
    def list_tools(self) -> List[Any]:
        return list(_TOOLS)

    def invoke_tool(self, module_id: str, params: Dict[str, Any]):
        try:
            data = _invoke_mobile(module_id, params)
            ok = bool(data.get("ok", True)) if isinstance(data, dict) else True
            err = "" if ok else str((data or {}).get("error") or "mobile tool failed")
            return ToolInvokeResponse(module_id=module_id, success=ok, result=data, error=err)
        except Exception as exc:
            return ToolInvokeResponse(module_id=module_id, success=False, error=str(exc)[:500])


harness_runtime = MobileHarnessRuntime()
