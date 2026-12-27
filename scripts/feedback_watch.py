"""Poll SASES feedback and acknowledge it for the DSH operator."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
import urllib.request
from pathlib import Path

BASE = os.environ.get("SASES_AGI_URL", "http://127.0.0.1:8099").rstrip("/")
TOKEN = os.environ.get("SASES_AGI_TOKEN", "")
if not TOKEN:
    try:
        TOKEN = Path("data/agi.fleet.token").read_text(encoding="utf-8").strip()
    except Exception:
        TOKEN = ""


def call(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body or {}).encode() if method != "GET" else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json",
                                          "X-SASES-AGI-Token": TOKEN})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def _local_report() -> None:
    """Read-only visibility for local SASES main-AGI feedback and approvals.

    The HZ feedback outbox only contains reports that were forwarded from a
    node. Local main-AGI feedback_inbox entries and local approval gates were
    previously invisible to the scheduled DSH inspection. This does not ACK,
    resolve, approve, or change anything.
    """
    db_path = os.environ.get("SASES_LOCAL_DB", "users.db")
    try:
        conn = sqlite3.connect("file:" + str(Path(db_path).resolve()) + "?mode=ro",
                               uri=True, timeout=3)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT id,conversation_id,source,severity,title,status,created_at "
                "FROM feedback_inbox WHERE status='unread' ORDER BY id LIMIT 20"
            ).fetchall()
            if rows:
                print(json.dumps({"local_main_agi_feedback": [dict(r) for r in rows]},
                                 ensure_ascii=False))
            approvals = conn.execute(
                "SELECT a.id,a.run_id,a.tool_id,a.created_at,r.conversation_id "
                "FROM approvals a JOIN supervisor_runs r ON r.id=a.run_id "
                "WHERE a.decision='pending' ORDER BY a.id DESC LIMIT 20"
            ).fetchall()
            if approvals:
                print(json.dumps({"local_pending_approvals": [dict(r) for r in approvals]},
                                 ensure_ascii=False))
        finally:
            conn.close()
    except Exception as exc:
        print(json.dumps({"local_report_error": str(exc)[:300]}, ensure_ascii=False))


def once() -> int:
    data = call("GET", "/feedback/pending?channel=dsh&peek=1")
    items = data.get("items") or []
    for item in items:
        print(json.dumps(item, ensure_ascii=False))
    if items:
        call("POST", "/feedback/ack", {"ids": [int(i["id"]) for i in items]})
    _local_report()
    return len(items)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--interval", type=int, default=300)
    args = parser.parse_args()
    while True:
        try:
            once()
        except Exception as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        if not args.loop:
            return 0
        time.sleep(max(30, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
