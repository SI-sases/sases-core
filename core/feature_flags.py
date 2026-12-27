"""Temporary feature flags."""
from __future__ import annotations

import os


def wisdom_enabled() -> bool:
    """智维空间入口。默认开启，供客户端作为工具入口使用；可用环境变量显式关闭。"""
    return os.environ.get("SASES_ZHIWEI_ENABLED", "1") in ("1", "true", "yes")
