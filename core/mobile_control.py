"""SASES 手机控制 P0 只读能力。

设计约束（P0）：
- 默认关闭：未显式启用时所有调用一律拒绝（E_DISABLED）。
- 不伪造授权：授权状态只来自显式 grant 记录，缺失即未授权（E_UNAUTHORIZED）。
- 只读：本模块不提供任何写操作（点击/输入/安装等）。
- 锁屏拒绝：设备处于锁屏状态时拒绝读取（E_LOCKED）。
- 不可用：桥接未接入时返回 E_UNAVAILABLE，不假装成功。
- 截图需单独授权（E_SCREENSHOT_DENIED），并写入审计。

状态存储为进程内内存结构，供本地开发者环境与单测使用；
真实设备桥接（Android SasesScreenCapture）通过 register_bridge 注入。
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, Optional

# ---- 错误码 ----
E_DISABLED = "E_DISABLED"
E_UNAUTHORIZED = "E_UNAUTHORIZED"
E_LOCKED = "E_LOCKED"
E_UNAVAILABLE = "E_UNAVAILABLE"
E_SCREENSHOT_DENIED = "E_SCREENSHOT_DENIED"
E_BAD_ARGS = "E_BAD_ARGS"

# 审计脱敏：任何敏感键名一律替换为 [redacted]，不记录明文输入。
_SECRET_KEY = re.compile(
    r"(pass(word|wd)?|pwd|token|authorization|cookie|secret|api[_-]?key|credential|session[_-]?id"
    r"|^text$|^input$|^content$|^value$|^keys$|^typed$)",
    re.IGNORECASE,
)
_SECRET_VALUE = re.compile(
    r"(?i)(bearer\s+[A-Za-z0-9._\-]+|(?:password|passwd|pwd|token|authorization|cookie|secret|api[_-]?key)\s*[=:]\s*\S+)"
)


def _redact(value: Any) -> Any:
    """递归脱敏：敏感键名整体替换，字符串中的凭据片段替换。"""
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            if _SECRET_KEY.search(str(k)):
                out[str(k)] = "[redacted]"
            else:
                out[str(k)] = _redact(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return _SECRET_VALUE.sub("[redacted]", value)
    return value


def _summarize(value: Any, limit: int = 200) -> str:
    """只保留结果摘要：先脱敏，再截断，不落明文输入/大段内容。"""
    text = str(_redact(value))
    text = _SECRET_VALUE.sub("[redacted]", text)
    return text[:limit]

READONLY_TOOLS = (
    "mobile.get_state",
    "mobile.get_ui",
    "mobile.screenshot",
    "mobile.wait_for",
)


class MobileControlError(Exception):
    """带错误码的手机控制拒绝异常。"""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code

    def to_result(self) -> Dict[str, Any]:
        return {"ok": False, "error_code": self.code, "error": self.message}


class MobileControl:
    """手机控制 P0 只读状态机。"""

    def __init__(self) -> None:
        self._enabled: bool = False          # 默认关闭
        self._authorized: bool = False       # 默认未授权
        self._screenshot_authorized: bool = False
        self._locked: bool = False
        self._bridge: Optional[Callable[[str, Dict[str, Any]], Any]] = None
        self._audit: list = []
        self._session_id: str = ""

    # ---- 配置面（由设置面板/管理员显式调用） ----
    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._record("set_enabled", {"enabled": self._enabled})

    def grant(self, authorized: bool = True) -> None:
        self._authorized = bool(authorized)
        self._record("grant", {"authorized": self._authorized})

    def grant_screenshot(self, authorized: bool = True) -> None:
        self._screenshot_authorized = bool(authorized)
        self._record("grant_screenshot", {"authorized": self._screenshot_authorized})

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        self._record("set_locked", {"locked": self._locked})

    def set_session(self, session_id: str) -> None:
        """绑定当前会话标识，仅用于审计关联，不参与授权判定。"""
        self._session_id = str(session_id or "")

    def register_bridge(self, bridge: Callable[[str, Dict[str, Any]], Any]) -> None:
        self._bridge = bridge

    # ---- 审计 ----
    def _record(self, action: str, detail: Dict[str, Any], tool: str = "") -> None:
        safe = _redact(dict(detail or {}))
        self._audit.append(
            {
                "ts": time.time(),
                "action": action,
                "tool": tool or action,
                "session": self._session_id,
                "detail": safe,
            }
        )

    def audit_log(self) -> list:
        """返回审计副本；副本同样脱敏，调用方无法通过审计拿到明文。"""
        return _redact(list(self._audit))

    # ---- 守卫 ----
    def _guard(self, tool: str, need_screenshot: bool = False) -> None:
        # 门禁顺序固定：启用 → 授权 → 截图单独授权 → 锁屏 → 桥接可用。
        # 截图授权先于锁屏判定，避免未授权截图时泄露设备锁屏状态。
        if not self._enabled:
            raise MobileControlError(E_DISABLED, "手机控制未启用")
        if not self._authorized:
            raise MobileControlError(E_UNAUTHORIZED, "未授权手机控制")
        if need_screenshot and not self._screenshot_authorized:
            raise MobileControlError(E_SCREENSHOT_DENIED, "未授权截图")
        if self._locked:
            raise MobileControlError(E_LOCKED, "设备处于锁屏状态")
        if self._bridge is None:
            raise MobileControlError(E_UNAVAILABLE, "手机控制桥接不可用")

    def _invoke(self, tool: str, args: Dict[str, Any], need_screenshot: bool = False) -> Dict[str, Any]:
        # 审计只记录工具名/时间/会话/结果摘要；参数中的输入与凭据不落盘。
        arg_keys = sorted(str(k) for k in (args or {}).keys())
        try:
            self._guard(tool, need_screenshot=need_screenshot)
            data = self._bridge(tool, dict(args or {}))
            self._record(tool, {"ok": True, "arg_keys": arg_keys, "summary": _summarize(data)}, tool=tool)
            return {"ok": True, "tool": tool, "data": data}
        except MobileControlError as exc:
            self._record(tool, {"ok": False, "error_code": exc.code, "arg_keys": arg_keys}, tool=tool)
            return exc.to_result()
        except Exception as exc:  # 桥接异常不冒泡
            self._record(tool, {"ok": False, "error_code": E_UNAVAILABLE, "arg_keys": arg_keys}, tool=tool)
            return {"ok": False, "error_code": E_UNAVAILABLE, "error": _summarize(exc)}

    # ---- 只读工具 ----
    def get_state(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._invoke("mobile.get_state", args or {})

    def get_ui(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._invoke("mobile.get_ui", args or {})

    def screenshot(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._invoke("mobile.screenshot", args or {}, need_screenshot=True)

    def wait_for(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._invoke("mobile.wait_for", args or {})


# 进程级单例
_INSTANCE: Optional[MobileControl] = None


def get_mobile_control() -> MobileControl:
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = MobileControl()
    return _INSTANCE


def reset_mobile_control() -> MobileControl:
    """测试用：重置为默认关闭状态。"""
    global _INSTANCE
    _INSTANCE = MobileControl()
    return _INSTANCE


def dispatch(tool: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """供工具注册表调用的统一入口。"""
    ctl = get_mobile_control()
    args = args or {}
    if tool in ("mobile.get_state", "mobile_get_state"):
        return ctl.get_state(args)
    if tool in ("mobile.get_ui", "mobile_get_ui"):
        return ctl.get_ui(args)
    if tool in ("mobile.screenshot", "mobile_screenshot"):
        return ctl.screenshot(args)
    if tool in ("mobile.wait_for", "mobile_wait_for"):
        return ctl.wait_for(args)
    return {"ok": False, "error_code": E_BAD_ARGS, "error": f"unknown tool: {tool}"}
