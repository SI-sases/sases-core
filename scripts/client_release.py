#!/usr/bin/env python3
"""Build a SASES client update bundle and manifest.

Example:
  python scripts/client_release.py --version 1.0.1-test --out dist/client_update.zip \
    --manifest dist/client_version.json --base-url http://127.0.0.1:8001/static/downloads/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import zipfile

ROOT_FILES = ("app_full.py", "requirements.txt", "boot_launcher.py", "BUILD_INFO.json", "主AGI.md")
ROOT_DIRS = ("core", "static", "scripts", "launcher", "wireguard", "harness_modules", "agi")
EXCLUDE_DIRS = {"__pycache__", ".git", "node_modules", ".pytest_cache", "downloads", "_ui_shots"}
CLIENT_ROOT_FILES = ROOT_FILES + ("启动SASES.vbs",)
SERVER_ROOT_FILES = ROOT_FILES
CLIENT_DIRS = tuple(d for d in ROOT_DIRS if d != "wireguard")
SERVER_DIRS = tuple(d for d in ROOT_DIRS if d != "launcher")
# Admin/dev-only operations must stay on the server side, never in client updates.
CLIENT_DEV_SCRIPTS = {
    "check_failover_ready.py", "check_node_versions.py", "cloud_reporter.py",
    "deploy_remote_b_f15.ps1", "feedback_relay.py", "feedback_watch.py",
    "fence_gate_smoke.py", "guangzhou_bootstrap.ps1", "hive_audit.py",
    "hive_failover_recover.py", "hive_failover_watchdog.py", "hive_fence_lease.py",
    "local_remote_download.py", "local_remote_download2.py",
    "local_remote_download_public.py", "local_worker_autostart.ps1",
    "node_watch.py", "ops_host_snapshot.py", "peer_pull_standby.py",
    "project_hive_alerts.py", "project_incidents.py", "run_hive_eval.py",
    "screen_agent.py", "standby_sync_check.py", "start_local_stack.ps1",
    "upload_chunked.py",
}


def _role_layout(role: str):
    if role == "client":
        return CLIENT_ROOT_FILES, CLIENT_DIRS
    if role == "server":
        return SERVER_ROOT_FILES, SERVER_DIRS
    return CLIENT_ROOT_FILES, ROOT_DIRS


def _skip_dir(base_dir: str, dirname: str) -> bool:
    if dirname in EXCLUDE_DIRS:
        return True
    if dirname.startswith(("build_", "build-", "dist_", "dist-", "dist.bak", "dist-bak")):
        return True
    if os.path.basename(base_dir) == "launcher" and dirname in ("build", "dist", "onedir"):
        return True
    return False


def _skip_file(dirname: str, name: str) -> bool:
    if name.endswith((".bak", ".bak2")) or ".bak-" in name or ".bak_" in name:
        return True
    if name.endswith(".broken") or ".broken_" in name:
        return True
    if name.startswith(("recover_once.bak", "recover_agent_once.bak")):
        return True
    if name == "license_priv.pem":
        return True
    return False


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build(root: str, out: str, version: str, build_id: str, role: str = "both") -> None:
    root_files, root_dirs = _role_layout(role)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name in root_files:
            path = os.path.join(root, name)
            if os.path.isfile(path):
                zf.write(path, name)
        for dirname in root_dirs:
            base_dir = os.path.join(root, dirname)
            if not os.path.isdir(base_dir):
                continue
            for base, dirs, files in os.walk(base_dir):
                dirs[:] = [d for d in dirs if not _skip_dir(base, d)]
                for name in files:
                    if _skip_file(base, name):
                        continue
                    path = os.path.join(base, name)
                    arc = os.path.relpath(path, root)
                    if role == "client" and os.path.dirname(arc) == "scripts" and name in CLIENT_DEV_SCRIPTS:
                        continue
                    zf.write(path, arc)
    return


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--version", required=True)
    parser.add_argument("--build", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--channel", default="test")
    parser.add_argument("--notes", default="")
    parser.add_argument("--min-version", default="0.0.0")
    parser.add_argument("--role", choices=("client", "server", "both"), default="both")
    args = parser.parse_args()

    build(args.root, args.out, args.version, args.build, args.role)
    filename = os.path.basename(args.out)
    manifest = {
        "channel": args.channel,
        "role": args.role,
        "version": args.version,
        "build": args.build or time.strftime("%Y%m%d%H%M%S"),
        "min_version": args.min_version,
        "published_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "package_url": args.base_url.rstrip("/") + "/" + filename,
        "sha256": _sha256(args.out),
        "size": os.path.getsize(args.out),
        "notes": args.notes,
    }
    with open(args.manifest, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
