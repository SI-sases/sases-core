"""Mobile harness runtime shell.

The desktop harness runtime executes desktop tools.  On Android only tools that
have an explicit mobile implementation may be listed here.  S4b2a deliberately
starts with an empty registry: no fake tools, no desktop fallbacks.
"""
from __future__ import annotations

from typing import Any, Dict, List


class MobileHarnessRuntime:
    def list_tools(self) -> List[Any]:
        return []

    def invoke_tool(self, module_id: str, params: Dict[str, Any]):
        raise RuntimeError("mobile harness tool not installed: %s" % module_id)


harness_runtime = MobileHarnessRuntime()
