"""Compact, targeted diagnostics for a failed node-graph run.

The node editor should not send the entire graph and all run history to an LLM
when one node fails.  This service extracts the latest run's failed nodes,
selects the earliest root cause, and returns only its upstream/downstream
neighbourhood for repair planning.
"""
from __future__ import annotations

import json

from core.services import node_graph_run_service, node_graph_service


def _load_results(row: dict) -> list[dict]:
    raw = row.get("result_json") or "[]"
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _walk(start: str, adjacency: dict[str, list[str]], limit: int = 16) -> list[str]:
    seen: list[str] = []
    queue = list(adjacency.get(start) or [])
    while queue and len(seen) < limit:
        current = queue.pop(0)
        if not current or current == start or current in seen:
            continue
        seen.append(current)
        queue.extend(adjacency.get(current) or [])
    return seen


def collect(user_id: int, owner_sases_id: str, graph_uid: str,
            node_id: str = "", error: str = "") -> dict:
    g = node_graph_service.get_graph(owner_sases_id, graph_uid)
    if not g:
        raise KeyError("graph not found")
    graph = g.get("graph") or {}
    nodes = {str(n.get("id")): n for n in (graph.get("nodes") or []) if isinstance(n, dict)}
    edges = [e for e in (graph.get("edges") or []) if isinstance(e, dict)]
    upstream: dict[str, list[str]] = {}
    downstream: dict[str, list[str]] = {}
    for edge in edges:
        src = str(edge.get("from") or "")
        dst = str(edge.get("to") or "")
        if src and dst:
            downstream.setdefault(src, []).append(dst)
            upstream.setdefault(dst, []).append(src)

    runs = node_graph_run_service.list_runs(user_id, graph_uid, limit=1)
    latest = runs[0] if runs else None
    results = _load_results(latest) if latest else []
    failures: list[dict] = []
    for item in results:
        if item.get("ok") is False:
            nid = str(item.get("id") or "")
            node = nodes.get(nid) or {}
            failures.append({"id": nid, "type": str(item.get("type") or node.get("node_type") or ""),
                             "error": str(item.get("error") or "")[:1200]})
    # The UI may know a failure before the durable result is refreshed.
    if node_id and not any(str(x.get("id")) == str(node_id) for x in failures):
        node = nodes.get(str(node_id)) or {}
        failures.append({"id": str(node_id), "type": str(node.get("node_type") or ""),
                         "error": str(error or "")[:1200]})

    candidate = None
    if node_id:
        candidate = next((x for x in failures if str(x.get("id")) == str(node_id)), None)
    if candidate is None:
        non_output = [x for x in failures if str(x.get("type") or "") != "si.output" and x.get("id")]
        candidate = (non_output[0] if non_output else (failures[0] if failures else None))

    target = None
    if candidate:
        nid = str(candidate.get("id") or "")
        node = nodes.get(nid) or {}
        target = {
            "id": nid,
            "type": str(candidate.get("type") or node.get("node_type") or ""),
            "error": str(candidate.get("error") or "")[:1200],
            "config": node.get("config") or {},
            "upstream": [{"id": x, "type": str((nodes.get(x) or {}).get("node_type") or "")}
                         for x in _walk(nid, upstream, limit=8)],
            "downstream": [{"id": x, "type": str((nodes.get(x) or {}).get("node_type") or "")}
                           for x in _walk(nid, downstream, limit=12)],
        }

    if target:
        summary = ("最近运行 %s，根因节点 %s（%s）：%s；上游 %s；下游受影响 %s" % (
            str((latest or {}).get("status") or "unknown"), target["id"], target["type"],
            target["error"][:500],
            ", ".join(x["id"] for x in target["upstream"]) or "无",
            ", ".join(x["id"] for x in target["downstream"]) or "无"))
    elif latest:
        summary = "最近运行 %s，没有失败节点。" % str(latest.get("status") or "unknown")
    else:
        summary = "尚无运行记录，无法提取失败节点。"

    return {
        "ok": True,
        "graph_uid": graph_uid,
        "run_id": str((latest or {}).get("run_id") or ""),
        "run_status": str((latest or {}).get("status") or ""),
        "failures": failures[:12],
        "target": target,
        "summary": summary[:3000],
        "has_failure": bool(failures),
    }
