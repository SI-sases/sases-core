"""手机控制 P0-1D 最小单元测试（只读门禁）。"""

import pytest

from core.mobile_control import (
    E_DISABLED,
    E_LOCKED,
    E_SCREENSHOT_DENIED,
    E_UNAUTHORIZED,
    E_UNAVAILABLE,
    MobileControl,
    dispatch,
    reset_mobile_control,
)


def _bridge(tool, args):
    return {"tool": tool, "args": args, "screen": "home"}


def _ready():
    ctl = MobileControl()
    ctl.set_enabled(True)
    ctl.grant(True)
    ctl.register_bridge(_bridge)
    return ctl


def test_default_disabled_rejects():
    ctl = MobileControl()
    res = ctl.get_state()
    assert res["ok"] is False
    assert res["error_code"] == E_DISABLED


def test_unauthorized_rejects():
    ctl = MobileControl()
    ctl.set_enabled(True)
    ctl.register_bridge(_bridge)
    res = ctl.get_ui()
    assert res["ok"] is False
    assert res["error_code"] == E_UNAUTHORIZED


def test_locked_rejects():
    ctl = _ready()
    ctl.set_locked(True)
    res = ctl.get_state()
    assert res["ok"] is False
    assert res["error_code"] == E_LOCKED


def test_screenshot_requires_separate_grant():
    ctl = _ready()
    denied = ctl.screenshot()
    assert denied["ok"] is False
    assert denied["error_code"] == E_SCREENSHOT_DENIED
    ctl.grant_screenshot(True)
    ok = ctl.screenshot({"quality": "low"})
    assert ok["ok"] is True
    assert ok["tool"] == "mobile.screenshot"
    assert ok["data"]["tool"] == "mobile.screenshot"


def test_disable_and_reset_reject():
    ctl = _ready()
    ctl.set_enabled(False)
    assert ctl.get_state()["error_code"] == E_DISABLED
    ctl2 = reset_mobile_control()
    assert ctl2.get_state()["error_code"] == E_DISABLED
    assert dispatch("mobile.get_state")["error_code"] == E_DISABLED


def test_sensitive_fields_redacted_in_audit():
    ctl = _ready()
    ctl.set_session("sess-1")
    ctl.get_state({"token": "abc123", "password": "p@ss", "note": "Bearer xyz.abc"})
    log = ctl.audit_log()
    assert log
    text = str(log)
    assert "abc123" not in text
    assert "p@ss" not in text
    assert "xyz.abc" not in text
    assert "[redacted]" in text


def test_result_fields_and_status_accurate():
    ctl = _ready()
    ok = ctl.get_state({"a": 1})
    assert set(ok.keys()) == {"ok", "tool", "data"}
    assert ok["ok"] is True and ok["tool"] == "mobile.get_state"
    assert ok["data"]["args"] == {"a": 1}
    ctl.register_bridge(None)
    bad = ctl.get_state()
    assert bad["ok"] is False and bad["error_code"] == E_UNAVAILABLE
    assert set(bad.keys()) == {"ok", "error_code", "error"}
    assert dispatch("mobile.unknown")["error_code"] == "E_BAD_ARGS"
