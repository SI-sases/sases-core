#!/usr/bin/env python3
"""Release gate for the official SASES Android app.

The official mobile package must be the full local-runtime app, never the old
WebView shell. This gate inspects the built APK and refuses release when the
Python/local assets are missing or when the launcher is not the single local
SASES entry.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

EXPECTED_PACKAGE = "com.sases.mobile"
EXPECTED_LAUNCHER = "com.sases.mobile.LocalFullActivity"
MIN_FULL_APK_BYTES = 15_000_000


def find_aapt2() -> str | None:
    candidates: list[Path] = []
    for env_name in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(env_name)
        if root:
            build_tools = Path(root) / "build-tools"
            if build_tools.is_dir():
                candidates.extend(sorted(build_tools.iterdir(), reverse=True))
    for tool_dir in candidates:
        for name in ("aapt2.exe", "aapt2"):
            path = tool_dir / name
            if path.is_file():
                return str(path)
    for name in ("aapt2.exe", "aapt2"):
        found = _which(name)
        if found:
            return found
    return None


def _which(name: str) -> str | None:
    import shutil

    return shutil.which(name)


def read_apk_entries(apk: Path) -> dict:
    if not apk.is_file():
        return {"ok": False, "errors": ["APK not found: " + str(apk)]}
    try:
        with zipfile.ZipFile(apk) as zf:
            names = zf.namelist()
    except Exception as exc:
        return {"ok": False, "errors": ["APK is not a readable zip: " + str(exc)]}
    size = apk.stat().st_size
    errors = []
    if size < MIN_FULL_APK_BYTES:
        errors.append(
            "APK is too small for the full local app (%d bytes < %d); shell packages are forbidden"
            % (size, MIN_FULL_APK_BYTES)
        )
    python_libs = [n for n in names if n.startswith("lib/") and "libpython" in n]
    if not python_libs:
        errors.append("missing bundled Python runtime libs (lib*/libpython*.so)")
    if not any(n.startswith("assets/chaquopy/") for n in names):
        errors.append("missing assets/chaquopy bootstrap assets")
    for required in (
        "assets/www/static/app.html",
        "assets/www/static/node_editor.html",
    ):
        if required not in names:
            errors.append("missing local web asset: " + required)
    return {
        "ok": not errors,
        "size": size,
        "python_lib_count": len(python_libs),
        "assets_www": any(n.startswith("assets/www/") for n in names),
        "errors": errors,
    }


def run_badging(apk: Path, aapt2_path: str) -> dict:
    try:
        proc = subprocess.run(
            [aapt2_path, "dump", "badging", str(apk)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except Exception as exc:
        return {"ok": False, "errors": ["aapt2 failed: " + str(exc)]}
    if proc.returncode != 0:
        return {"ok": False, "errors": ["aapt2 returned %d: %s" % (proc.returncode, proc.stderr[:300])]}
    return parse_badging(proc.stdout)


def parse_badging(text: str) -> dict:
    package = ""
    version_code = ""
    version_name = ""
    launchers: list[str] = []
    for line in (text or "").splitlines():
        if line.startswith("package:"):
            match = re.search(r"name='([^']+)'", line)
            if match:
                package = match.group(1)
            match = re.search(r"versionCode='([^']+)'", line)
            if match:
                version_code = match.group(1)
            match = re.search(r"versionName='([^']+)'", line)
            if match:
                version_name = match.group(1)
        if line.startswith("launchable-activity:"):
            match = re.search(r"name='([^']+)'", line)
            if match:
                launchers.append(match.group(1))
    errors = []
    if package != EXPECTED_PACKAGE:
        errors.append("package is %r, expected %r" % (package, EXPECTED_PACKAGE))
    if len(launchers) != 1:
        errors.append("expected exactly one launcher, found %d: %s" % (len(launchers), launchers))
    elif launchers[0] != EXPECTED_LAUNCHER:
        errors.append("launcher is %r, expected %r" % (launchers[0], EXPECTED_LAUNCHER))
    return {
        "ok": not errors,
        "package": package,
        "version_code": version_code,
        "version_name": version_name,
        "launchers": launchers,
        "errors": errors,
    }


def inspect_apk(apk: Path, aapt2_path: str | None = None) -> dict:
    result = read_apk_entries(apk)
    result.setdefault("errors", [])
    if aapt2_path:
        badging = run_badging(apk, aapt2_path)
        result["badging"] = badging
        if not badging.get("ok"):
            result["errors"].extend(badging.get("errors") or [])
    else:
        result["errors"].append("aapt2 not found; cannot verify the single-launcher manifest gate")
    result["ok"] = not result["errors"]
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("apk")
    parser.add_argument("--aapt2", default="")
    args = parser.parse_args()
    aapt2_path = args.aapt2 or find_aapt2()
    result = inspect_apk(Path(args.apk), aapt2_path)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
