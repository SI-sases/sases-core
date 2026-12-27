"""Operator-assisted Android APK install for an explicitly confirmed session.

Requires --confirm. Uses the normal system installer and clicks only the
install/continue-install button after the user has explicitly authorized it.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ADB = "adb"
CONFIRM_TEXTS = {"继续安装", "安装", "Install", "Continue", "继续"}


def _run(args, timeout=30, check=False):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=check)


def _focus(serial):
    r = _run([ADB, "-s", serial, "shell", "dumpsys", "activity", "activities"], 25)
    m = re.search(r"mResumedActivity:.*?u0\s+([^\s/]+)", r.stdout or "")
    return m.group(1) if m else ""


def _dump(serial):
    _run([ADB, "-s", serial, "shell", "uiautomator", "dump", "/sdcard/sases-window.xml"], 25)
    target = Path(tempfile.gettempdir()) / "sases-window.xml"
    r = _run([ADB, "-s", serial, "pull", "/sdcard/sases-window.xml", str(target)], 25)
    if not target.is_file():
        return None
    try:
        return ET.parse(str(target)).getroot()
    except Exception:
        return None
    finally:
        target.unlink(missing_ok=True)


def _candidates(root):
    found = []
    for node in root.iter():
        text = (node.attrib.get("text") or "").strip()
        desc = (node.attrib.get("content-desc") or "").strip()
        label = text or desc
        if label in CONFIRM_TEXTS:
            bounds = node.attrib.get("bounds") or ""
            m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
            if m:
                x1, y1, x2, y2 = map(int, m.groups())
                found.append((label, (x1 + x2) // 2, (y1 + y2) // 2))
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", required=True)
    ap.add_argument("--apk", required=True)
    ap.add_argument("--confirm", action="store_true", help="explicitly authorized GUI confirmation")
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--launch", default="", help="package/activity to launch after install")
    args = ap.parse_args()
    if not args.confirm:
        print("refusing: --confirm is required for system installer clicks", file=sys.stderr)
        return 2
    apk = Path(args.apk)
    if not apk.is_file():
        print("apk not found: " + str(apk), file=sys.stderr)
        return 2
    remote = "/data/local/tmp/sases-auto-install.apk"
    r = _run([ADB, "-s", args.serial, "push", str(apk), remote], 120)
    print("[push]", (r.stdout or r.stderr).strip()[:300], flush=True)
    if r.returncode != 0:
        return r.returncode
    proc = subprocess.Popen(
        [ADB, "-s", args.serial, "shell", "pm", "install", "-r", remote],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    deadline = time.time() + args.timeout
    clicked = 0
    output = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            output = proc.stdout.read() if proc.stdout else ""
            break
        focus = _focus(args.serial)
        if "packageinstaller" in focus.lower():
            root = _dump(args.serial)
            if root is not None:
                cands = _candidates(root)
                if cands:
                    label, x, y = cands[0]
                    rr = _run([ADB, "-s", args.serial, "shell", "input", "tap", str(x), str(y)], 20)
                    clicked += 1
                    print("[confirm] tap", label, x, y, "rc=" + str(rr.returncode), flush=True)
                    time.sleep(1.5)
                    continue
        time.sleep(0.7)
    if proc.poll() is None:
        proc.kill()
        print("install timeout", file=sys.stderr)
        return 1
    if proc.returncode != 0:
        print("install failed: " + (output or "unknown")[:500], file=sys.stderr)
        return proc.returncode
    print("[install]", (output or "Success").strip(), "clicked=" + str(clicked), flush=True)
    _run([ADB, "-s", args.serial, "shell", "rm", "-f", remote], 15)
    if args.launch:
        lr = _run([ADB, "-s", args.serial, "shell", "am", "start", "-n", args.launch], 25)
        print("[launch]", (lr.stdout or lr.stderr).strip()[:300], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
