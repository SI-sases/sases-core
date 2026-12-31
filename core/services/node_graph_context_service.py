"""Bounded serialization for node-graph planner / chat context.

Small graphs keep the original JSON.  Large graphs are reduced to counts, a
complete id:type node index, edge endpoints and a small query-relevant node
detail set, so the context stays valid JSON instead of being cut mid-object.
"""
from __future__ import annotations

import json
import re


def _terms(text: str) -> set[str]:
    raw = str(text or "").lower()
    words = set(re.findall(r"[a-z0-9_]{2,}", raw))
    for seq in re.findall(r"[\u4e00-\u9fff]+", raw):
        for i in range(max(0, len(seq) - 1)):
            words.add(seq[i:i + 2])
    return words


def _node_text(node: dict) -> str:
    return " ".join([
        str(node.get("id") or ""), str(node.get("node_type") or ""),
        str(node.get("name") or ""), str(node.get("config") or ""),
    ]).lower()


def _node_detail(node: dict, limit: int = 700) -> dict:
    cfg = node.get("config") if isinstance(node.get("config"), dict) else {}
    cfg_text = json.dumps(cfg, ensure_ascii=False)
    if len(cfg_text) > limit:
        cfg_text = cfg_text[:limit] + "…"
    return {
        "id": node.get("id"),
        "type": node.get("node_type"),
        "x": node.get("x"), "y": node.get("y"), "z": node.get("z"),
        "config": cfg_text,
    }


def build(graph: dict, text: str = "", max_chars: int = 12000) -> str:
    graph = graph if isinstance(graph, dict) else {}
    max_chars = max(800, int(max_chars or 12000))
    full = json.dumps(graph, ensure_ascii=False)
    if len(full) <= max_chars:
        return full

    nodes = [n for n in (graph.get("nodes") or []) if isinstance(n, dict)]
    edges = [e for e in (graph.get("edges") or []) if isinstance(e, dict)]
    terms = _terms(text)
    scored = []
    for node in nodes:
        hay = _node_text(node)
        score = sum(1 for term in terms if term in hay)
        scored.append((score, str(node.get("id") or ""), node))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    relevant = [node for score, _id, node in scored if score > 0][:14]
    if len(relevant) < 6:
        relevant += [node for _score, _id, node in scored
                     if node not in relevant][:6 - len(relevant)]

    compact = {
        "truncated": True,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "node_index": [
            str(n.get("id") or "") + ":" + str(n.get("node_type") or "")
            for n in nodes
        ],
        "edges": [
            " -> ".join(str(e.get(k) or "") for k in ("from", "to"))
            for e in edges[:1200]
        ],
        "nodes": [_node_detail(n) for n in relevant],
        "layer_count": len(graph.get("layers") or []),
        "has_timeline": bool(graph.get("timeline")),
    }
    if len(edges) > 1200:
        compact["edges_truncated"] = True

    # Drop the largest sections first, never cutting JSON syntax.  The node
    # index is kept as long as possible because it identifies all nodes.
    while len(json.dumps(compact, ensure_ascii=False)) > max_chars:
        if compact["nodes"]:
            compact["nodes"].pop()
            continue
        if compact["edges"]:
            compact["edges"].pop()
            compact["edges_truncated"] = True
            continue
        if compact["node_index"]:
            compact["node_index"].pop()
            compact["node_index_truncated"] = True
            continue
        break
    return json.dumps(compact, ensure_ascii=False)
