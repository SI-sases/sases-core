# core/harness_models.py (mobile, stdlib-only)
# -*- coding: utf-8 -*-
"""Harness 数据模型（移动端纯 stdlib 实现，禁止依赖 pydantic）。

字段与根 core/harness_models.py 保持一一对应，仅把 BaseModel 换成 dataclass。
"""
from dataclasses import dataclass, field, asdict
from typing import Dict, Any, List, Optional


class _ModelCompat:
    """提供与 pydantic 常用序列化接口同名的最小兼容方法。"""

    def model_dump(self) -> Dict[str, Any]:
        return asdict(self)

    def dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ModuleManifest(_ModelCompat):
    """Harness 模块清单，定义在模块目录的 manifest.json 中"""
    id: str
    name: str
    description: str = ""
    version: str = "1.0.0"
    capabilities: List[str] = field(default_factory=list)
    permissions: List[str] = field(default_factory=list)
    entrypoint: str = "main.py"
    icon: Optional[str] = None
    node_type: str = "harness"
    aliases: List[str] = field(default_factory=list)
    params: Dict[str, Any] = field(default_factory=dict)
    cost: Dict[str, Any] = field(default_factory=dict)
    tier: str = "core"
    category: str = "general"


@dataclass
class ToolDefinition(_ModelCompat):
    """工具定义，用于返回给调用方"""
    module_id: str
    name: str
    description: str
    capabilities: List[str]
    permissions: List[str]
    version: str
    node_type: str
    aliases: List[str] = field(default_factory=list)
    params: Dict[str, Any] = field(default_factory=dict)
    cost: Dict[str, Any] = field(default_factory=dict)
    tier: str = "core"
    category: str = "general"


@dataclass
class ToolInvokeRequest(_ModelCompat):
    """调用工具请求体"""
    module_id: str
    params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolInvokeResponse(_ModelCompat):
    """调用工具响应体"""
    module_id: str
    success: bool
    result: Any = None
    error: Optional[str] = None
    data: Any = None
    display: Optional[str] = None
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    truncated: bool = False
    duration_ms: int = 0
