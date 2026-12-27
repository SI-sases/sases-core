"""Allowlisted pytest runner for explicitly named test files."""
from __future__ import annotations

import subprocess
import sys

from .path_policy import check as _check_path, root as _root


MAX_TESTS = 20


def run(args: dict) -> dict:
    raw = args.get("tests") or args.get("paths") or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        return {"ok": False, "error": "tests list is required"}
    if len(raw) > MAX_TESTS:
        return {"ok": False, "error": f"at most {MAX_TESTS} test files"}
    root = _root().resolve()
    tests = []
    for item in raw:
        try:
            target = _check_path(str(item)).resolve()
            rel = target.relative_to(root)
            if not rel.parts or rel.parts[0] != "tests" or target.suffix != ".py":
                return {"ok": False, "error": "only tests/*.py files are allowed"}
            if not target.is_file():
                return {"ok": False, "error": f"test file not found: {rel.as_posix()}"}
            tests.append(rel.as_posix())
        except PermissionError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    try:
        timeout = max(1, min(int(args.get("timeout") or 120), 300))
    except (TypeError, ValueError):
        timeout = 120
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", *tests, "-q"],
            cwd=str(root), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, shell=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"pytest timed out after {timeout}s", "tests": tests}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "tests": tests}
    output = (proc.stdout or "") + (proc.stderr or "")
    return {"ok": proc.returncode == 0, "returncode": proc.returncode,
            "tests": tests, "output": output[-64000:],
            "truncated": len(output) > 64000, "cwd": str(root)}
