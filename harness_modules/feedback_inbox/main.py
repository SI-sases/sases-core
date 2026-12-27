"""Feedback inbox helpers for the main AGI."""
from __future__ import annotations

import os
import sys


def run(params):
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    os.environ.setdefault("SASES_FS_ROOT", repo_root)
    params = params or {}
    action = str(params.get("action") or "list").strip().lower()
    try:
        limit = max(1, min(int(params.get("limit") or 10), 50))
    except (TypeError, ValueError):
        limit = 10

    from core.services import feedback_inbox_service, agent_feedback_service

    if action == "list":
        items = feedback_inbox_service.pending(limit=limit)
        out = []
        for item in items:
            row = dict(item)
            row["body"] = str(row.get("body") or "")[:2000]
            out.append(row)
        return {"ok": True, "action": action, "count": len(out), "items": out}

    if action == "deliver":
        ids = params.get("ids") or []
        if not isinstance(ids, list) or not ids:
            return {"ok": False, "error": "ids must be a non-empty list"}
        if len(ids) > 50:
            return {"ok": False, "error": "at most 50 ids per call"}
        marked = feedback_inbox_service.mark_delivered([int(x) for x in ids])
        return {"ok": True, "action": action, "delivered_count": int(marked)}

    if action == "resolve":
        ids = params.get("ids") or []
        if not isinstance(ids, list) or not ids:
            return {"ok": False, "error": "ids must be a non-empty list"}
        if len(ids) > 50:
            return {"ok": False, "error": "at most 50 ids per call"}
        resolved = []
        for raw in ids:
            try:
                if feedback_inbox_service.resolve(int(raw)):
                    resolved.append(int(raw))
            except (TypeError, ValueError):
                continue
        return {"ok": True, "action": action, "resolved": resolved, "count": len(resolved)}

    if action == "list_agent":
        items = agent_feedback_service.list_items(status="open", limit=limit)
        return {"ok": True, "action": action, "count": len(items), "items": items}

    if action == "resolve_agent":
        ids = params.get("ids") or []
        if not isinstance(ids, list) or not ids:
            return {"ok": False, "error": "ids must be a non-empty list"}
        if len(ids) > 50:
            return {"ok": False, "error": "at most 50 ids per call"}
        resolved = []
        for raw in ids:
            try:
                if agent_feedback_service.update_status(int(raw), "resolved"):
                    resolved.append(int(raw))
            except (TypeError, ValueError):
                continue
        return {"ok": True, "action": action, "resolved": resolved, "count": len(resolved)}

    return {"ok": False, "error": "unknown action: " + action}
