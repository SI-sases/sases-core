#!/usr/bin/env python3
"""Write BUILD_INFO.json for the exact deployed source revision."""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import subprocess
from pathlib import Path


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="BUILD_INFO.json")
    parser.add_argument("--commit", help="explicit commit; otherwise read from git")
    parser.add_argument("--branch", help="explicit branch; otherwise read from git")
    parser.add_argument("--built-at", help="ISO timestamp; otherwise use UTC now")
    args = parser.parse_args()

    commit = args.commit or _git("rev-parse", "--short", "HEAD")
    branch = args.branch or _git("rev-parse", "--abbrev-ref", "HEAD")
    built_at = args.built_at or _dt.datetime.now(_dt.timezone.utc).isoformat(
        timespec="seconds"
    )
    data = {"branch": branch, "commit": commit, "built_at": built_at}
    Path(args.output).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.output}: {commit} ({branch})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
