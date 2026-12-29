"""Mobile harness runtime.

Only tools backed by the existing Android MobileControlBridge are registered.
No desktop tools, no synthetic success: every action delegates to the Java
bridge, which enforces its own authorization / sensitive-page checks.
"""
from __future__ import annotations

import json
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
    _def("mobile.state", "手机状态", "读取手机无障碍/控制状态"),
    _def("mobile.snapshot", "手机界面快照", "读取当前无障碍 UI 快照"),
    _def("mobile.tap_node", "点击节点", "按 view_id/text/content_description 点击节点", {
        "view_id": _param("string", "节点 resource-id"),
        "text": _param("string", "节点文本"),
        "content_description": _param("string", "节点 contentDescription"),
    }),
    _def("mobile.set_text", "输入文本", "在匹配节点输入文本", {
        "view_id": _param("string", "节点 resource-id"),
        "text": _param("string", "节点文本"),
        "content_description": _param("string", "节点 contentDescription"),
        "value": _param("string", "要输入的文本"),
    }),
    _def("mobile.key", "按键", "执行 back/home/recents", {
        "key": _param("string", "back/home/recents"),
    }),
    _def("mobile.launch_app", "启动应用", "启动指定包名应用", {
        "package": _param("string", "Android 包名"),
    }),
    _def("mobile.scroll", "滚动节点", "滚动匹配节点", {
        "view_id": _param("string", "节点 resource-id"),
        "text": _param("string", "节点文本"),
        "content_description": _param("string", "节点 contentDescription"),
        "direction": _param("string", "forward/backward"),
    }),
    _def("mobile.long_press", "长按节点", "长按匹配节点", {
        "view_id": _param("string", "节点 resource-id"),
        "text": _param("string", "节点文本"),
        "content_description": _param("string", "节点 contentDescription"),
    }),
    _def("mobile.swipe", "滑动", "坐标滑动", {
        "x1": _param("int", "起点 x"), "y1": _param("int", "起点 y"),
        "x2": _param("int", "终点 x"), "y2": _param("int", "终点 y"),
        "duration": _param("int", "持续时间 ms"),
    }),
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
    if module_id == "mobile.state":
        return json.loads(str(bridge.getAccessibilityStatus()))
    if module_id == "mobile.snapshot":
        return json.loads(str(bridge.getReadOnlyUiSnapshot()))
    if module_id == "mobile.tap_node":
        return json.loads(str(bridge.tapNode(_text(p.get("view_id") or p.get("viewId")),
                                               _text(p.get("text")),
                                               _text(p.get("content_description") or p.get("contentDescription")))))
    if module_id == "mobile.set_text":
        return json.loads(str(bridge.setTextNode(_text(p.get("view_id") or p.get("viewId")),
                                                 _text(p.get("text")),
                                                 _text(p.get("content_description") or p.get("contentDescription")),
                                                 _text(p.get("value")))))
    if module_id == "mobile.key":
        return json.loads(str(bridge.keyAction(_text(p.get("key")))))
    if module_id == "mobile.launch_app":
        return json.loads(str(bridge.launchApp(_text(p.get("package") or p.get("package_name")))))
    if module_id == "mobile.scroll":
        return json.loads(str(bridge.scrollNode(_text(p.get("view_id") or p.get("viewId")),
                                                _text(p.get("text")),
                                                _text(p.get("content_description") or p.get("contentDescription")),
                                                _text(p.get("direction")))))
    if module_id == "mobile.long_press":
        return json.loads(str(bridge.longPressNode(_text(p.get("view_id") or p.get("viewId")),
                                                   _text(p.get("text")),
                                                   _text(p.get("content_description") or p.get("contentDescription")))))
    if module_id == "mobile.swipe":
        return json.loads(str(bridge.swipe(
            int(p.get("x1") or 0), int(p.get("y1") or 0),
            int(p.get("x2") or 0), int(p.get("y2") or 0),
            int(p.get("duration") or 450),
        )))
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
