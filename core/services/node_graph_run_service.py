"""Minimal graph runner: plan, tool nodes, agent nodes."""
from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time

from core.db import db_cursor, _ensure_column
from core.services import chat_service, node_graph_service, tool_policy


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _node_cache_key(node: dict, edges: list, existing_keys: dict) -> str:
    """Stable cache key from node config and upstream cache keys."""
    nid = str(node.get("id") or "")
    upstream = []
    for e in edges:
        if str(e.get("to")) != nid:
            continue
        src = str(e.get("from") or "")
        upstream.append((
            src,
            str(e.get("from_port") or e.get("from_slot") or ""),
            str(e.get("to_port") or e.get("to_slot") or ""),
            str(existing_keys.get(src) or ""),
        ))
    upstream.sort()
    payload = [1, str(node.get("node_type") or ""), node.get("config") or {}, upstream]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _hex_mix(a: str, b: str, weight: float = 0.5) -> str:
    """Mix two #RRGGBB colors; invalid values fall back to the second color."""
    try:
        aa = str(a or "").lstrip("#")
        bb = str(b or "").lstrip("#")
        if len(aa) == 3:
            aa = "".join(ch * 2 for ch in aa)
        if len(bb) == 3:
            bb = "".join(ch * 2 for ch in bb)
        av = [int(aa[i:i + 2], 16) for i in (0, 2, 4)]
        bv = [int(bb[i:i + 2], 16) for i in (0, 2, 4)]
        w = max(0.0, min(1.0, float(weight)))
        return "#" + "".join("%02x" % int(av[i] * (1 - w) + bv[i] * w) for i in range(3))
    except Exception:
        return str(b or a or "#38a3d1")


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_graph_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                graph_uid TEXT NOT NULL,
                node_id TEXT NOT NULL,
                run_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT '{}',
                cache_key TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(graph_uid,node_id)
            )
        """)
        _ensure_column(cur, "node_graph_results", "cache_key", "TEXT NOT NULL DEFAULT ''")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_graph_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT UNIQUE NOT NULL,
                graph_uid TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                result_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                finished_at TEXT NOT NULL DEFAULT ''
            )
        """)
        _ensure_column(cur, "node_graph_runs", "parent_run_id", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(cur, "node_graph_runs", "conversation_id", "INTEGER")


def _edge_source(e: dict, by_id_results: dict):
    """Select a group's named output when the edge uses a group output port."""
    src = by_id_results.get(e.get("from"))
    if not src:
        return None
    if str(src.get("type") or "") == "si.group":
        outputs = (src.get("result") or {}).get("outputs")
        if isinstance(outputs, dict):
            port = str(e.get("from_port") or e.get("from_slot") or "any")
            if port in outputs:
                return {"id": src.get("id"), "type": "si.group", "result": outputs[port]}
    return src


def _upstream_map(nid: str, edges: list, by_id_results: dict) -> dict:
    """Return {to_slot: upstream_result} for one node, including list values."""
    out = {}
    for e in edges:
        if str(e.get("to")) != str(nid):
            continue
        src = _edge_source(e, by_id_results)
        if not src:
            continue
        slot = str(e.get("to_slot") or e.get("to_port") or "in")
        out[slot] = src
    return out


def _group_input_pairs(input_map: list, upstream: list) -> list:
    """Bind named group edge ports first; legacy any edges bind in edge order."""
    pending = list(upstream)
    pairs = []
    for spec in input_map:
        field = str((spec or {}).get("field") or "path") if isinstance(spec, dict) else "path"
        for i, item in enumerate(pending):
            if str(item.get("to_port") or "") == field:
                pairs.append((spec, pending.pop(i)))
                break
    for spec in input_map:
        if any(spec is existing for existing, _ in pairs):
            continue
        idx = next((i for i, item in enumerate(pending)
                    if str(item.get("to_port") or "") in ("", "any", "in")), None)
        if idx is None:
            break
        pairs.append((spec, pending.pop(idx)))
    return pairs


def _upstream_list(nid: str, edges: list, by_id_results: dict) -> list:
    out = []
    for e in edges:
        if str(e.get("to")) != str(nid):
            continue
        src = _edge_source(e, by_id_results)
        if src:
            out.append({"from": e.get("from"), "to": src, "to_port": str(e.get("to_port") or e.get("to_slot") or "")})
    return out


def _bind_media_inputs(ntype: str, cfg: dict, nid: str, edges: list, by_id_results: dict) -> dict:
    """Bind media config fields from upstream edge results when not set."""
    local = dict(cfg or {})
    upstream = _upstream_map(nid, edges, by_id_results)
    if not upstream:
        return local
    values = {}
    for slot, item in upstream.items():
        result = item.get("result")
        value = result if isinstance(result, str) else None
        if isinstance(result, dict):
            value = result.get("output") or result.get("path") or result.get("video") or result.get("audio")
        if value:
            values[slot] = value
    if ntype in ("si.media.audio.concat", "si.media.video.concat"):
        if not local.get("inputs"):
            items = []
            for e in edges:
                if str(e.get("to")) != str(nid):
                    continue
                src = by_id_results.get(e.get("from"))
                if not src:
                    continue
                result = src.get("result")
                value = (result.get("output") or result.get("path")) if isinstance(result, dict) else result
                if value:
                    items.append(value)
            if items:
                local["inputs"] = items
        return local
    if ntype == "si.media.video.mux_audio":
        if not local.get("video"):
            local["video"] = values.get("video") or ""
        if not local.get("audio"):
            local["audio"] = values.get("audio") or ""
        return local
    if ntype == "si.compose.video":
        images = []
        audio = ""
        for e in edges:
            if str(e.get("to")) != str(nid):
                continue
            src = by_id_results.get(e.get("from"))
            if not src:
                continue
            result = src.get("result")
            value = (result.get("output") or result.get("path") or result.get("video") or result.get("audio")) if isinstance(result, dict) else result
            if not value:
                continue
            slot = str(e.get("to_slot") or e.get("to_port") or "in")
            if slot == "audio":
                audio = value
            elif slot == "images" or slot in ("image", "in", "any"):
                images.append(value)
        if not local.get("images"):
            local["images"] = images
        if not local.get("audio"):
            local["audio"] = audio
        return local
    if not local.get("path"):
        for key in ("video", "audio", "path", "any", "in"):
            if values.get(key):
                local["path"] = values[key]
                break
    return local


def _bind_image_inputs(ntype: str, cfg: dict, nid: str, edges: list, by_id_results: dict) -> dict:
    """Bind named image ports into image service config."""
    local = dict(cfg or {})
    upstream = _upstream_map(nid, edges, by_id_results)
    if not upstream:
        return local
    values = {}
    for slot, item in upstream.items():
        result = item.get("result")
        value = (result.get("output") or result.get("path") or result.get("image") or result.get("video") or result.get("audio")) if isinstance(result, dict) else result
        if value:
            values[slot] = value
    if ntype == "si.image.composite":
        local["base_path"] = local.get("base_path") or values.get("base") or ""
        local["overlay_path"] = local.get("overlay_path") or values.get("overlay") or ""
        local["mask_path"] = local.get("mask_path") or values.get("mask") or local.get("mask") or ""
        return local
    if ntype == "si.image.mask":
        local["path"] = local.get("path") or values.get("image") or values.get("path") or ""
        local["mask_path"] = local.get("mask_path") or values.get("mask") or local.get("mask") or ""
        return local
    if not local.get("path"):
        for slot in ("image", "path", "video", "any", "in"):
            if values.get(slot):
                local["path"] = values[slot]
                break
    return local


def _order(graph: dict) -> list[str]:
    nodes = {str(n["id"]): n for n in (graph.get("nodes") or [])}
    indeg = {k: 0 for k in nodes}
    adj = {k: [] for k in nodes}
    for e in graph.get("edges") or []:
        a, b = str(e.get("from")), str(e.get("to"))
        if a in nodes and b in nodes:
            adj[a].append(b); indeg[b] += 1
    q = [k for k, v in indeg.items() if v == 0]
    out = []
    while q:
        k = q.pop(0); out.append(k)
        for nxt in adj[k]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0: q.append(nxt)
    if len(out) != len(nodes):
        raise ValueError("graph has a cycle")
    return out


# Node editor is CDK-gated and currently all node-graph runs are free.
# Legacy per-agent run pricing is intentionally disabled; do not re-enable
# without an explicit product/CDK billing decision.
NODE_PRICES: dict[str, float] = {}


def quote_graph(graph: dict) -> dict:
    items = []
    total = 0.0
    for n in graph.get("nodes") or []:
        ntype = str(n.get("node_type") or "")
        cost = float(NODE_PRICES.get(ntype, 0.0))
        items.append({"id": n.get("id"), "node_type": ntype, "cost": cost})
        total += cost
    return {"estimated_cost": round(total, 6), "items": items}


def _run_3d_job(graph_uid: str, nid: str, ntype: str, cfg: dict, upstream: list, user_id: int) -> dict:
    from core.services import geometry_service, node_job_service
    job = node_job_service.create_job(graph_uid, nid, ntype, user_id)
    node_job_service.update_job(job["job_id"], status="running", progress=5)
    last_exc = None
    out = None
    for attempt in range(1, 4):
        try:
            out = geometry_service.run_node(ntype, cfg, upstream)
            try:
                artifact = node_job_service.register_file(out.get("output") or "", graph_uid, nid, user_id, "video" if ntype == "si.3d.render" else "geometry", out.get("format") or "")
                out["artifact_id"] = artifact["artifact_id"]
            except Exception:
                pass
            out["job_id"] = job["job_id"]
            node_job_service.update_job(job["job_id"], status="succeeded", progress=100)
            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            node_job_service.update_job(job["job_id"], status="running", progress=min(90, 5 + attempt * 25), error=str(exc))
    if last_exc is not None:
        node_job_service.update_job(job["job_id"], status="failed", error=str(last_exc))
        return {"id": nid, "type": ntype, "ok": False, "error": str(last_exc)[:300], "job_id": job["job_id"], "child_run_id": job["job_id"]}
    return {"id": nid, "type": ntype, "ok": True, "result": out, "job_id": job["job_id"], "child_run_id": job["job_id"]}


def _report_node_failure(graph_uid: str, node_id: str, node_type: str, error: str, attempts: int, user_id: int, job_id: str = "", parent_run_id: str = "", child_run_id: str = "") -> None:
    try:
        import json as _json
        from core.services import feedback_inbox_service
        body = {"graph_uid": graph_uid, "node_id": node_id, "node_type": node_type,
                "attempts": attempts, "error": str(error)[:2000], "user_id": int(user_id), "parent_run_id": parent_run_id}
        feedback_inbox_service.add(source="node_graph", severity="P1",
                                   title="节点执行失败：" + node_type,
                                   body=_json.dumps(body, ensure_ascii=False),
                                   dedupe_key="node_graph:" + graph_uid + ":" + node_id + ":" + node_type)
    except Exception:
        pass
    try:
        import json as _json
        from core.services import incident_service, agent_feedback_service
        incident_service.record(parent_run_id=(parent_run_id or graph_uid), child_run_id=(child_run_id or job_id), agent_id=node_type,
                                status="failed", error_code=agent_feedback_service.classify(error),
                                retryable=True, attempts=int(attempts),
                                evidence=_json.dumps({"node_id": node_id, "error": str(error)[:1500]}, ensure_ascii=False),
                                suggested_action="主 AGI 检查节点配置或替换节点后重试")
    except Exception:
        pass


async def run(user_id: int, owner_sases_id: str, graph_uid: str, dry_run: bool = True, approve: bool = False, max_cost: float | None = None, parent_run_id: str = "", conversation_id: int | None = None, run_id: str = "", group_depth: int = 0, reuse_cache: bool = False) -> dict:
    g = node_graph_service.get_graph(owner_sases_id, graph_uid)
    if not g:
        raise KeyError("graph not found")
    graph_obj = g.get("graph") or {}
    if graph_obj.get("nodes"):
        node_graph_service.validate_graph(owner_sases_id, graph_obj, graph_uid=graph_uid)
    order = _order(graph_obj)
    nodes = {str(n["id"]): n for n in graph_obj.get("nodes", [])}
    plan = [{"id": nid, "node_type": nodes[nid].get("node_type")} for nid in order]
    price = quote_graph(g.get("graph") or {})
    if max_cost is not None and price["estimated_cost"] > float(max_cost) + 1e-9:
        raise ValueError("estimated cost exceeds max_cost")
    if dry_run:
        return {"graph_uid": graph_uid, "dry_run": True, "plan": plan, "quote": price}
    ensure_schema()
    run_id = str(run_id or ("gr_" + secrets.token_hex(8)))
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT OR IGNORE INTO node_graph_runs(run_id,graph_uid,user_id,status,created_at,parent_run_id,conversation_id) VALUES(?,?,?,?,?,?,?)", (run_id, graph_uid, user_id, "running", _now(), str(parent_run_id or ""), conversation_id))
        cur.execute("UPDATE node_graph_runs SET status='running' WHERE run_id=?", (run_id,))
    cost = float(price["estimated_cost"])
    charged = False
    if cost > 0:
        from core.services import credit_ledger_service as _ledger
        with db_cursor(commit=True) as cur:
            _ledger.ensure_user_account_cur(cur, user_id)
            _ledger.hold_cur(cur, "user:" + str(int(user_id)), "graph_run:" + run_id, cost, "graph_run", run_id, "graph_run:" + run_id)
            _ledger.sync_user_projection_cur(cur, int(user_id))
        charged = True
    results = []
    by_id_results = {}
    edges = (g.get("graph") or {}).get("edges") or []
    cache_keys = {}
    for _nid in order:
        cache_keys[_nid] = _node_cache_key(nodes[_nid], edges, cache_keys)
    previous_results = {}
    if reuse_cache:
        with db_cursor() as _cache_cur:
            _prev_rows = _cache_cur.execute(
                "SELECT node_id,status,result_json,cache_key FROM node_graph_results WHERE graph_uid=?",
                (graph_uid,)).fetchall()
            previous_results = {str(r["node_id"]): dict(r) for r in _prev_rows}
    status = "completed"
    parallel_done = set()
    # Independent agent/subagent roots can run as parallel child AGIs.
    agent_roots = [nid for nid in order
                   if nid not in parallel_done and str(nodes[nid].get("node_type") or "") in ("si.agent", "si.subagent")
                   and not any(str(e.get("to")) == str(nid) for e in edges)]
    if reuse_cache:
        agent_roots = []
    if len(agent_roots) > 1:
        async def _run_agent_root(nid):
            n = nodes[nid]; ntype = str(n.get("node_type") or "")
            cfg = n.get("config") or {}
            prompt = str(cfg.get("prompt") or "").strip()
            if not prompt:
                return {"id": nid, "type": ntype, "ok": False, "error": ntype + " requires config.prompt"}
            child_run_id = "child_" + secrets.token_hex(6)
            try:
                text = await chat_service.call_default_agent_chat(user_id, prompt)
                return {"id": nid, "type": ntype, "ok": True, "result": str(text)[:1000], "child_run_id": child_run_id}
            except Exception as exc:
                return {"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300], "child_run_id": child_run_id}
        _outs = await asyncio.gather(*[_run_agent_root(nid) for nid in agent_roots], return_exceptions=True)
        for nid, out in zip(agent_roots, _outs):
            if isinstance(out, Exception):
                out = {"id": nid, "type": str(nodes[nid].get("node_type") or ""), "ok": False, "error": str(out)[:300]}
            results.append(out); parallel_done.add(nid)
            if out.get("ok"):
                by_id_results[nid] = out
            else:
                status = "partial"
                _report_node_failure(graph_uid, nid, str(nodes[nid].get("node_type") or ""), str(out.get("error") or ""), 1, user_id, "", parent_run_id, str(out.get("child_run_id") or ""))
    # Independent 3D roots can also run as parallel branches.
    geom_roots = [nid for nid in order
                  if nid not in parallel_done and str(nodes[nid].get("node_type") or "").startswith("si.3d.")
                  and not any(str(e.get("to")) == str(nid) for e in edges)]
    if reuse_cache:
        geom_roots = []
    if len(geom_roots) > 1:
        from core.services import geometry_service as _geom, node_job_service as _jobs
        async def _run_geom_root(nid):
            n = nodes[nid]; ntype = str(n.get("node_type") or ""); cfg = n.get("config") or {}
            job = _jobs.create_job(graph_uid, nid, ntype, user_id)
            _jobs.update_job(job["job_id"], status="running", progress=5)
            last = None
            for attempt in range(1, 4):
                try:
                    out = await asyncio.to_thread(_geom.run_node, ntype, cfg, [])
                    try:
                        art = _jobs.register_file(out.get("output") or "", graph_uid, nid, user_id, "geometry", out.get("format") or "")
                        out["artifact_id"] = art["artifact_id"]
                    except Exception:
                        pass
                    out["job_id"] = job["job_id"]
                    _jobs.update_job(job["job_id"], status="succeeded", progress=100)
                    return {"id": nid, "type": ntype, "ok": True, "result": out, "child_run_id": job["job_id"]}
                except Exception as exc:
                    last = exc
                    _jobs.update_job(job["job_id"], status="running", progress=min(90, 5 + attempt * 25), error=str(exc))
            _jobs.update_job(job["job_id"], status="failed", error=str(last))
            return {"id": nid, "type": ntype, "ok": False, "error": str(last)[:300], "job_id": job["job_id"], "child_run_id": job["job_id"]}
        _gouts = await asyncio.gather(*[_run_geom_root(nid) for nid in geom_roots], return_exceptions=True)
        for nid, out in zip(geom_roots, _gouts):
            if isinstance(out, Exception):
                out = {"id": nid, "type": str(nodes[nid].get("node_type") or ""), "ok": False, "error": str(out)[:300]}
            results.append(out); parallel_done.add(nid)
            if out.get("ok"):
                by_id_results[nid] = out
            else:
                status = "partial"
                _report_node_failure(graph_uid, nid, str(nodes[nid].get("node_type") or ""), str(out.get("error") or ""), 3, user_id, str(out.get("job_id") or ""), parent_run_id, str(out.get("child_run_id") or ""))
    # 3D dependency layers: each layer runs in parallel when all nodes are 3D.
    try:
        from core.services import node_graph_schedule_service as _sched
        _layers = _sched.layers(g.get("graph") or {})
        if reuse_cache:
            _layers = []
        for _layer in _layers:
            _ids = [x["id"] for x in _layer.get("nodes") or []]
            _ids = [x for x in _ids if x not in parallel_done]
            if len(_ids) < 2:
                continue
            if not all(str(nodes[x].get("node_type") or "").startswith("si.3d.") for x in _ids):
                continue
            _deps_ok = all(any(str(e.get("to")) == str(x) for e in edges) is False or
                           all(str(e.get("from")) in by_id_results for e in edges if str(e.get("to")) == str(x))
                           for x in _ids)
            if not _deps_ok:
                continue
            async def _run_layer_3d(x):
                ntype = str(nodes[x].get("node_type") or "")
                upstream = [by_id_results[e.get("from")] for e in edges if str(e.get("to")) == str(x) and e.get("from") in by_id_results]
                return await asyncio.to_thread(_run_3d_job, graph_uid, x, ntype, nodes[x].get("config") or {}, upstream, user_id)
            _louts = await asyncio.gather(*[_run_layer_3d(x) for x in _ids], return_exceptions=True)
            for x, out in zip(_ids, _louts):
                if isinstance(out, Exception):
                    out = {"id": x, "type": str(nodes[x].get("node_type") or ""), "ok": False, "error": str(out)[:300]}
                results.append(out); parallel_done.add(x)
                if out.get("ok"):
                    by_id_results[x] = out
                else:
                    status = "partial"
                    _report_node_failure(graph_uid, x, str(nodes[x].get("node_type") or ""), str(out.get("error") or ""), 3, user_id, str(out.get("job_id") or ""), parent_run_id, str(out.get("child_run_id") or ""))
    except ValueError:
        pass
    # Homogeneous agent/media/tool dependency layers also run in parallel.
    try:
        from core.services import node_graph_schedule_service as _sched2
        _layers2 = _sched2.layers(g.get("graph") or {})
        if reuse_cache:
            _layers2 = []
        for _layer in _layers2:
            _ids = [x["id"] for x in _layer.get("nodes") or [] if x["id"] not in parallel_done]
            if len(_ids) < 2:
                continue
            if not all(str(nodes[x].get("node_type") or "") in ("si.agent", "si.subagent") for x in _ids) and not all(str(nodes[x].get("node_type") or "").startswith("si.media.") for x in _ids) and not all(str(nodes[x].get("node_type") or "") == "si.tool" for x in _ids):
                continue
            _deps_ok = all(all(str(e.get("from")) in by_id_results for e in edges if str(e.get("to")) == str(x)) for x in _ids)
            if not _deps_ok:
                continue
            async def _run_generic(x):
                ntype = str(nodes[x].get("node_type") or ""); cfg = nodes[x].get("config") or {}
                if ntype in ("si.agent", "si.subagent"):
                    prompt = str(cfg.get("prompt") or "").strip()
                    if not prompt:
                        return {"id": x, "type": ntype, "ok": False, "error": ntype + " requires config.prompt"}
                    cid = "child_" + secrets.token_hex(6)
                    try:
                        agent_id = str(cfg.get("agent_id") or "").strip()
                        if agent_id:
                            text = await chat_service.call_agent_chat(user_id, agent_id, prompt)
                        else:
                            text = await chat_service.call_default_agent_chat(user_id, prompt)
                        return {"id": x, "type": ntype, "ok": True, "result": str(text)[:1000], "child_run_id": cid, "agent_id": agent_id}
                    except Exception as exc:
                        return {"id": x, "type": ntype, "ok": False, "error": str(exc)[:300], "child_run_id": cid}
                if ntype.startswith("si.media."):
                    from core.services import media_service as _media2
                    try:
                        local_cfg = _bind_media_inputs(ntype, cfg, x, edges, by_id_results)
                        return {"id": x, "type": ntype, "ok": True, "result": await asyncio.to_thread(_media2.run_node, ntype, local_cfg)}
                    except Exception as exc:
                        return {"id": x, "type": ntype, "ok": False, "error": str(exc)[:300]}
                from core.services import tool_executor as _tools2
                tool = str(cfg.get("tool") or "")
                if not tool:
                    return {"id": x, "type": "si.tool", "ok": False, "error": "si.tool requires config.tool"}
                try:
                    out = await _tools2.run(tool, cfg.get("params") or {}, cfg, approve, run_id + ":" + x)
                    return {"id": x, "type": "si.tool", "ok": out.get("ok"), "result": out.get("result"), "servers": out.get("servers"), "error": out.get("error")}
                except Exception as exc:
                    return {"id": x, "type": "si.tool", "ok": False, "error": str(exc)[:300]}
            _gouts = await asyncio.gather(*[_run_generic(x) for x in _ids], return_exceptions=True)
            for x, out in zip(_ids, _gouts):
                if isinstance(out, Exception):
                    out = {"id": x, "type": str(nodes[x].get("node_type") or ""), "ok": False, "error": str(out)[:300]}
                results.append(out); parallel_done.add(x)
                if out.get("ok"):
                    by_id_results[x] = out
                else:
                    status = "partial"
                    _report_node_failure(graph_uid, x, str(nodes[x].get("node_type") or ""), str(out.get("error") or ""), 1, user_id, "", parent_run_id, str(out.get("child_run_id") or ""))
    except ValueError:
        pass
    # Independent media/tool roots can run in parallel too.
    media_roots = [nid for nid in order
                   if nid not in parallel_done and str(nodes[nid].get("node_type") or "").startswith("si.media.")
                   and not any(str(e.get("to")) == str(nid) for e in edges)]
    if reuse_cache:
        media_roots = []
    if len(media_roots) > 1:
        from core.services import media_service as _media
        async def _run_media_root(nid):
            n = nodes[nid]; ntype = str(n.get("node_type") or ""); cfg = n.get("config") or {}
            try:
                out = await asyncio.to_thread(_media.run_node, ntype, cfg)
                return {"id": nid, "type": ntype, "ok": True, "result": out}
            except Exception as exc:
                return {"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300]}
        _mouts = await asyncio.gather(*[_run_media_root(nid) for nid in media_roots], return_exceptions=True)
        for nid, out in zip(media_roots, _mouts):
            if isinstance(out, Exception):
                out = {"id": nid, "type": str(nodes[nid].get("node_type") or ""), "ok": False, "error": str(out)[:300]}
            results.append(out); parallel_done.add(nid)
            if out.get("ok"):
                by_id_results[nid] = out
            else:
                status = "partial"
                _report_node_failure(graph_uid, nid, str(nodes[nid].get("node_type") or ""), str(out.get("error") or ""), 1, user_id, "", parent_run_id)
    tool_roots = [nid for nid in order
                  if nid not in parallel_done and str(nodes[nid].get("node_type") or "") == "si.tool"
                  and not any(str(e.get("to")) == str(nid) for e in edges)]
    if reuse_cache:
        tool_roots = []
    if len(tool_roots) > 1:
        from core.services import tool_executor as _tools
        async def _run_tool_root(nid):
            n = nodes[nid]; cfg = n.get("config") or {}; tool = str(cfg.get("tool") or "")
            if not tool:
                return {"id": nid, "type": "si.tool", "ok": False, "error": "si.tool requires config.tool"}
            out = await _tools.run(tool, cfg.get("params") or {}, cfg, approve, run_id + ":" + nid)
            return {"id": nid, "type": "si.tool", "ok": out.get("ok"), "result": out.get("result"), "servers": out.get("servers"), "error": out.get("error")}
        _touts = await asyncio.gather(*[_run_tool_root(nid) for nid in tool_roots], return_exceptions=True)
        for nid, out in zip(tool_roots, _touts):
            if isinstance(out, Exception):
                out = {"id": nid, "type": "si.tool", "ok": False, "error": str(out)[:300]}
            results.append(out); parallel_done.add(nid)
            if out.get("ok"):
                by_id_results[nid] = out
            else:
                status = "partial"
                _report_node_failure(graph_uid, nid, "si.tool", str(out.get("error") or ""), 1, user_id, "", parent_run_id)
    try:
        for nid in order:
            if nid in parallel_done:
                continue
            n = nodes[nid]
            ntype = str(n.get("node_type") or "")
            cfg = n.get("config") or {}
            if reuse_cache:
                _prev = previous_results.get(nid)
                if (_prev and str(_prev.get("status") or "") == "ok"
                        and str(_prev.get("cache_key") or "") == str(cache_keys.get(nid) or "")):
                    _up_ok = True
                    for _e in edges:
                        if str(_e.get("to")) != str(nid):
                            continue
                        _src = by_id_results.get(str(_e.get("from")))
                        if not _src or _src.get("ok") is False:
                            _up_ok = False
                            break
                    if _up_ok:
                        try:
                            _cached = json.loads(_prev.get("result_json") or "{}")
                        except Exception:
                            _cached = None
                        if isinstance(_cached, dict) and _cached.get("ok") is not False:
                            _cached["cached"] = True
                            by_id_results[nid] = _cached
                            results.append(_cached)
                            continue
            if ntype == "si.task":
                results.append({"id": nid, "type": ntype, "ok": True})
                continue
            if ntype == "si.output":
                upstream = _upstream_map(nid, edges, by_id_results)
                if not upstream:
                    results.append({"id": nid, "type": ntype, "ok": False,
                                    "error": "si.output requires an input (upstream failed or disconnected)"})
                    status = "partial"
                    continue
                src = next(iter(upstream.values()))
                source = src.get("result")
                final = {"source_id": src.get("id"), "source_type": src.get("type"), "final": source}
                if isinstance(source, dict):
                    for key in ("output", "path", "artifact_id", "url", "format", "text", "result", "artifacts"):
                        if key in source and key not in final:
                            final[key] = source[key]
                row = {"id": nid, "type": ntype, "ok": True, "result": final, "final": True}
                results.append(row)
                by_id_results[nid] = row
                continue
            if ntype == "si.group":
                if int(group_depth or 0) >= 4:
                    raise ValueError("si.group nesting too deep (max 4)")
                inline = cfg.get("graph")
                graph_ref = str(cfg.get("graph_uid") or "").strip()
                if graph_ref and str(graph_ref) == str(graph_uid):
                    raise ValueError("si.group cannot reference its own graph")
                if graph_ref:
                    ref = node_graph_service.get_graph(owner_sases_id, graph_ref)
                    if not ref:
                        raise ValueError("si.group graph_uid not found")
                    inline = ref.get("graph") or {}
                if not isinstance(inline, dict):
                    raise ValueError("si.group requires config.graph or config.graph_uid")
                internal = json.loads(json.dumps(inline))
                upstream = _upstream_list(nid, edges, by_id_results)
                if upstream:
                    input_map = cfg.get("input_map")
                    if isinstance(input_map, list) and input_map:
                        for spec, item in _group_input_pairs(input_map, upstream):
                            target_node = str((spec or {}).get("node") or "") if isinstance(spec, dict) else str(spec)
                            field = str((spec or {}).get("field") or "path") if isinstance(spec, dict) else "path"
                            source = (item.get("to") or {}).get("result")
                            value = (source.get("output") or source.get("path")) if isinstance(source, dict) else source
                            for inner_node in internal.get("nodes") or []:
                                if str(inner_node.get("id")) == target_node:
                                    inner_node.setdefault("config", {})[field] = value
                                    break
                    elif cfg.get("input_node"):
                        src = (upstream[0].get("to") or {})
                        source = src.get("result")
                        value = (source.get("output") or source.get("path")) if isinstance(source, dict) else source
                        field = str(cfg.get("input_field") or "path")
                        for inner_node in internal.get("nodes") or []:
                            if str(inner_node.get("id")) == str(cfg.get("input_node")):
                                inner_node.setdefault("config", {})[field] = value
                                break
                temp = node_graph_service.create_graph(owner_sases_id, "group:" + nid, graph=internal)
                try:
                    sub = await run(user_id, owner_sases_id, temp["graph_uid"], False, approve, None,
                                    run_id + ":" + nid, conversation_id, group_depth=group_depth + 1)
                finally:
                    try:
                        node_graph_service.delete_graph(owner_sases_id, temp["graph_uid"])
                    except Exception:
                        pass
                output_map = cfg.get("output_map")
                if isinstance(output_map, list) and output_map:
                    outputs = {}
                    for i, spec in enumerate(output_map):
                        if not isinstance(spec, dict):
                            raise ValueError("si.group output_map entry must be an object")
                        port = str(spec.get("port") or spec.get("name") or spec.get("field") or ("out" + str(i)))
                        node_id = str(spec.get("node") or "")
                        match = next((rr for rr in (sub.get("results") or [])
                                      if str(rr.get("id")) == node_id), None)
                        if match is None:
                            raise ValueError("si.group output_map node not found: " + node_id)
                        if not match.get("ok"):
                            raise ValueError("si.group output_map node failed: " + node_id)
                        outputs[port] = match.get("result")
                    row = {"id": nid, "type": ntype, "ok": True,
                           "result": {"group": True, "sub_run_id": sub.get("run_id"),
                                      "final": next(iter(outputs.values())) if outputs else {},
                                      "outputs": outputs}}
                    results.append(row)
                    by_id_results[nid] = row
                    continue
                target = str(cfg.get("output_node") or "")
                chosen = None
                for rr in sub.get("results") or []:
                    if target and str(rr.get("id")) == target:
                        chosen = rr
                        break
                    if not target and rr.get("type") == "si.output" and rr.get("ok"):
                        chosen = rr
                        break
                if target and chosen is None:
                    raise ValueError("si.group output_node not found: " + target)
                if not target and chosen is None:
                    raise ValueError("si.group requires output_node or an internal si.output")
                if not chosen.get("ok"):
                    raise ValueError("si.group subgraph produced no output: " + str(chosen or "")[:200])
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"group": True, "sub_run_id": sub.get("run_id"), "final": chosen.get("result")}}
                results.append(row)
                by_id_results[nid] = row
                continue
            if ntype == "si.tool":
                tool = str(cfg.get("tool") or "")
                args = cfg.get("params") or {}
                if not tool:
                    raise ValueError("si.tool requires config.tool")
                from core.services import tool_executor
                out = await tool_executor.run(tool, args, cfg, approve, run_id + ":" + nid)
                results.append({"id": nid, "type": ntype, "ok": out.get("ok"), "result": out.get("result"), "servers": out.get("servers"), "error": out.get("error")})
                if not out.get("ok"):
                    status = "failed"; break
                continue
            if ntype in ("si.agent", "si.subagent"):
                prompt = str(cfg.get("prompt") or "").strip()
                if not prompt:
                    raise ValueError(ntype + " requires config.prompt")
                agent_id = str(cfg.get("agent_id") or "").strip()
                if agent_id:
                    text = await chat_service.call_agent_chat(user_id, agent_id, prompt)
                else:
                    text = await chat_service.call_default_agent_chat(user_id, prompt)
                row = {"id": nid, "type": ntype, "ok": True, "result": str(text)[:1000], "agent_id": agent_id}
                results.append(row)
                by_id_results[nid] = row
                continue
            if ntype == "si.image.load":
                from pathlib import Path
                from core.services import upload_service
                raw_path = str(cfg.get("path") or "").strip()
                if not raw_path:
                    raise ValueError("si.image.load requires config.path")
                image_path = Path(upload_service.UPLOAD_DIR) / Path(raw_path).name if raw_path.startswith("/uploads/") else Path(raw_path)
                if not image_path.is_file():
                    raise ValueError("image not found")
                url = "/uploads/" + image_path.name if raw_path.startswith("/uploads/") else ""
                row = {"id": nid, "type": ntype, "ok": True, "result": {"output": str(image_path), "url": url, "format": image_path.suffix.lower().lstrip(".")}}
                results.append(row)
                by_id_results[nid] = row
                continue
            if ntype.startswith("si.document."):
                from core.services import document_service, node_job_service
                job = node_job_service.create_job(graph_uid, nid, ntype, user_id)
                node_job_service.update_job(job["job_id"], status="running", progress=5)
                local_cfg = dict(cfg)
                if not local_cfg.get("path"):
                    for e in edges:
                        if str(e.get("to")) == str(nid) and e.get("from") in by_id_results:
                            r = (by_id_results[e.get("from")] or {}).get("result") or {}
                            local_cfg["path"] = r.get("output") or r.get("path") or ""
                            break
                try:
                    out = await asyncio.to_thread(document_service.run_node, ntype, local_cfg)
                    if out.get("output"):
                        art = node_job_service.register_file(out.get("output") or "", graph_uid, nid, user_id, "document", out.get("format") or "")
                        out["artifact_id"] = art["artifact_id"]
                    out["job_id"] = job["job_id"]
                    node_job_service.update_job(job["job_id"], status="succeeded", progress=100)
                    by_id_results[nid] = {"id": nid, "type": ntype, "ok": True, "result": out, "job_id": job["job_id"]}
                    results.append(by_id_results[nid])
                except Exception as exc:
                    node_job_service.update_job(job["job_id"], status="failed", error=str(exc))
                    _report_node_failure(graph_uid, nid, ntype, str(exc), 1, user_id, job["job_id"], parent_run_id)
                    results.append({"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300], "job_id": job["job_id"]})
                    status = "partial"
                continue
            if ntype == "si.capability.run":
                from core.services import capability_service as _cap
                cap_id = str(cfg.get("capability_id") or "").strip()
                if not cap_id:
                    results.append({"id": nid, "type": ntype, "ok": False, "error": "capability.run requires config.capability_id"})
                    status = "partial"
                    continue
                cap_inputs = []
                for e in edges:
                    if str(e.get("to")) != str(nid):
                        continue
                    src = by_id_results.get(e.get("from"))
                    src_result = (src or {}).get("result") if isinstance(src, dict) else None
                    if not isinstance(src_result, dict):
                        continue
                    aid = str(src_result.get("artifact_id") or "").strip()
                    pth = str(src_result.get("output") or src_result.get("path") or "").strip()
                    if aid:
                        cap_inputs.append({"artifact_id": aid})
                    elif pth:
                        cap_inputs.append({"path": pth})
                cap_params = cfg.get("params") or {}
                if isinstance(cap_params, str):
                    try:
                        cap_params = json.loads(cap_params) if cap_params.strip() else {}
                    except Exception:
                        results.append({"id": nid, "type": ntype, "ok": False, "error": "capability params must be valid JSON"})
                        status = "partial"
                        continue
                if not isinstance(cap_params, dict):
                    cap_params = {}
                try:
                    out = await asyncio.to_thread(_cap.run_capability, user_id, cap_id, cap_inputs, cap_params, graph_uid, nid)
                    if not out.get("ok"):
                        raise ValueError(str(out.get("error") or "capability failed"))
                    art = out.get("artifact") or {}
                    out_path = str(art.get("path") or out.get("output") or "")
                    row = {"id": nid, "type": ntype, "ok": True, "job_id": out.get("job_id") or "",
                           "result": {"output": out_path, "artifact_id": art.get("artifact_id") or "",
                                      "format": art.get("format") or out.get("format") or "json",
                                      "report": out.get("report") or {}, "capability_id": cap_id,
                                      "capability_job_id": out.get("job_id") or "",
                                      "artifacts": out.get("artifacts") or []}}
                    by_id_results[nid] = row
                    results.append(row)
                except Exception as exc:
                    results.append({"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300]})
                    status = "partial"
                continue
            if ntype.startswith("si.image."):
                from core.services import image_edit_service, node_job_service
                job = node_job_service.create_job(graph_uid, nid, ntype, user_id)
                node_job_service.update_job(job["job_id"], status="running", progress=5)
                local_cfg = _bind_image_inputs(ntype, cfg, nid, edges, by_id_results)
                try:
                    out = await asyncio.to_thread(image_edit_service.run_node, ntype, local_cfg)
                    art = node_job_service.register_file(out.get("output") or "", graph_uid, nid, user_id, "image", out.get("format") or "png")
                    out["artifact_id"] = art["artifact_id"]; out["job_id"] = job["job_id"]
                    node_job_service.update_job(job["job_id"], status="succeeded", progress=100)
                    by_id_results[nid] = {"id": nid, "type": ntype, "ok": True, "result": out, "job_id": job["job_id"]}
                    results.append(by_id_results[nid])
                except Exception as exc:
                    node_job_service.update_job(job["job_id"], status="failed", error=str(exc))
                    _report_node_failure(graph_uid, nid, ntype, str(exc), 1, user_id, job["job_id"], parent_run_id)
                    results.append({"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300], "job_id": job["job_id"]})
                    status = "partial"
                continue
            if ntype.startswith("si.media.") or ntype == "si.compose.video":
                from core.services import media_service, node_job_service
                job = node_job_service.create_job(graph_uid, nid, ntype, user_id)
                node_job_service.update_job(job["job_id"], status="running", progress=5)
                last = None
                out = None
                for attempt in range(1, 4):
                    try:
                        local_cfg = _bind_media_inputs(ntype, cfg, nid, edges, by_id_results)
                        out = await asyncio.to_thread(media_service.run_node, ntype, local_cfg)
                        if out.get("output"):
                            art = node_job_service.register_file(out.get("output") or "", graph_uid, nid, user_id, "video" if (ntype.startswith("si.media.video.") or ntype == "si.compose.video") else "audio", out.get("format") or "")
                            out["artifact_id"] = art["artifact_id"]
                        out["job_id"] = job["job_id"]
                        node_job_service.update_job(job["job_id"], status="succeeded", progress=100)
                        last = None
                        break
                    except Exception as exc:
                        last = exc
                        node_job_service.update_job(job["job_id"], status="running", progress=min(90, 5 + attempt * 25), error=str(exc))
                if last is not None:
                    node_job_service.update_job(job["job_id"], status="failed", error=str(last))
                    _report_node_failure(graph_uid, nid, ntype, str(last), 3, user_id, job["job_id"], parent_run_id)
                    results.append({"id": nid, "type": ntype, "ok": False, "error": str(last)[:300], "job_id": job["job_id"]})
                    status = "partial"
                else:
                    by_id_results[nid] = {"id": nid, "type": ntype, "ok": True, "result": out, "job_id": job["job_id"]}
                    results.append(by_id_results[nid])
                continue
            if ntype.startswith("si.midi.device."):
                from core.services import midi_device_service, node_job_service
                job = node_job_service.create_job(graph_uid, nid, ntype, user_id)
                info = midi_device_service.resolve(cfg)
                node_job_service.update_job(job["job_id"], status="failed", error=info.get("error") or "midi device unbound")
                _report_node_failure(graph_uid, nid, ntype, info.get("error") or "midi device unbound", 1, user_id, job["job_id"], parent_run_id)
                results.append({"id": nid, "type": ntype, "ok": False, "error": info.get("error") or "midi device unbound", "result": info, "job_id": job["job_id"]})
                status = "partial"
                continue
            if ntype.startswith("si.audio.device."):
                from core.services import audio_device_service, node_job_service
                job = node_job_service.create_job(graph_uid, nid, ntype, user_id)
                node_job_service.update_job(job["job_id"], status="running", progress=5)
                try:
                    if ntype == "si.audio.device.input":
                        import uuid
                        out_path = str(__import__("pathlib").Path("data/artifacts") / ("rec_" + uuid.uuid4().hex[:16] + ".wav"))
                        info = await asyncio.to_thread(audio_device_service.record, cfg, out_path, float(cfg.get("duration") or 2.0))
                        art = node_job_service.register_file(info["output"], graph_uid, nid, user_id, "audio", "wav")
                        info["artifact_id"] = art["artifact_id"]; info["url"] = "/artifacts/" + __import__("pathlib").Path(info["output"]).name
                    else:
                        info = await asyncio.to_thread(audio_device_service.play, cfg)
                    node_job_service.update_job(job["job_id"], status="succeeded", progress=100)
                    by_id_results[nid] = {"id": nid, "type": ntype, "ok": True, "result": info, "job_id": job["job_id"]}
                    results.append(by_id_results[nid])
                except Exception as exc:
                    node_job_service.update_job(job["job_id"], status="failed", error=str(exc))
                    _report_node_failure(graph_uid, nid, ntype, str(exc), 1, user_id, job["job_id"], parent_run_id)
                    results.append({"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300], "job_id": job["job_id"]})
                    status = "partial"
                continue
            if ntype == "si.music.instrument":
                from core.services import music_instrument_service
                from core.services import node_job_service
                job = node_job_service.create_job(graph_uid, nid, ntype, user_id)
                info = music_instrument_service.resolve(cfg)
                if info.get("status") == "unbound":
                    node_job_service.update_job(job["job_id"], status="failed", error=info.get("error") or "instrument unbound")
                    _report_node_failure(graph_uid, nid, ntype, info.get("error") or "instrument unbound", 1, user_id, job["job_id"], parent_run_id)
                    results.append({"id": nid, "type": ntype, "ok": False, "error": info.get("error") or "instrument unbound", "result": info, "job_id": job["job_id"]})
                    status = "partial"
                else:
                    node_job_service.update_job(job["job_id"], status="succeeded", progress=100)
                    by_id_results[nid] = {"id": nid, "type": ntype, "ok": True, "result": info, "job_id": job["job_id"]}
                    results.append(by_id_results[nid])
                continue
            if ntype.startswith("si.music."):
                from core.services import music_service, node_job_service
                job = node_job_service.create_job(graph_uid, nid, ntype, user_id)
                node_job_service.update_job(job["job_id"], status="running", progress=5)
                try:
                    upstream = [by_id_results[e.get("from")] for e in edges if str(e.get("to")) == str(nid) and e.get("from") in by_id_results]
                    out = await asyncio.to_thread(music_service.run_node, ntype, cfg, upstream)
                    if out.get("output"):
                        art = node_job_service.register_file(out.get("output") or "", graph_uid, nid, user_id, "audio", out.get("format") or "wav")
                        out["artifact_id"] = art["artifact_id"]
                    out["job_id"] = job["job_id"]
                    node_job_service.update_job(job["job_id"], status="succeeded", progress=100)
                    by_id_results[nid] = {"id": nid, "type": ntype, "ok": True, "result": out, "job_id": job["job_id"]}
                    results.append(by_id_results[nid])
                except Exception as exc:
                    node_job_service.update_job(job["job_id"], status="failed", error=str(exc))
                    _report_node_failure(graph_uid, nid, ntype, str(exc), 1, user_id, job["job_id"], parent_run_id)
                    results.append({"id": nid, "type": ntype, "ok": False, "error": str(exc)[:300], "job_id": job["job_id"]})
                    status = "partial"
                continue
            if ntype in ("si.3d.box", "si.3d.import", "si.3d.image", "si.3d.transform", "si.3d.export", "si.3d.render"):
                upstream = [by_id_results[e.get("from")] for e in edges if str(e.get("to")) == str(nid) and e.get("from") in by_id_results]
                out = _run_3d_job(graph_uid, nid, ntype, cfg, upstream, user_id)
                results.append(out)
                if not out.get("ok"):
                    _report_node_failure(graph_uid, nid, ntype, str(out.get("error") or ""), 3, user_id, out.get("job_id") or "", parent_run_id, out.get("child_run_id") or "")
                    status = "partial"
                else:
                    by_id_results[nid] = out
                continue
            if ntype.startswith("si.character."):
                from core.services import game_character_library as _characters
                item = _characters.get(ntype)
                if not item:
                    results.append({"id": nid, "type": ntype, "ok": False,
                                    "error": "unknown character node: " + ntype})
                    status = "partial"
                    continue
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "character", "id": item["id"], "name": item["name"],
                                  "avatar": item["avatar"]}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.color.value":
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "color", "value": str(cfg.get("value") or "#38a3d1")}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.color.palette":
                colors = cfg.get("colors") if isinstance(cfg.get("colors"), dict) else {}
                if not colors:
                    colors = {"background": "#eef9ff", "surface": "#ffffff",
                              "text": "#173b54", "accent": "#38a3d1"}
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "palette", "colors": colors}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.color.mix":
                up = _upstream_map(nid, edges, by_id_results)
                av = ((up.get("a") or {}).get("result") or {}).get("value") or cfg.get("a") or "#38a3d1"
                bv = ((up.get("b") or {}).get("result") or {}).get("value") or cfg.get("b") or "#ffffff"
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "color", "value": _hex_mix(av, bv, cfg.get("weight", 0.5))}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.game.text":
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "text", "text": str(cfg.get("text") or ""),
                                  "style": cfg.get("style") or {}}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.game.image":
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "image", "path": str(cfg.get("path") or ""),
                                  "style": cfg.get("style") or {}}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.game.button":
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "button", "label": str(cfg.get("label") or "按钮"),
                                  "action": str(cfg.get("action") or "")}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.game.nav":
                items = cfg.get("items") if isinstance(cfg.get("items"), list) else []
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "nav", "items": items}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.game.station":
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "station", "facility_type": str(cfg.get("facility_type") or "补给站")}}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype in ("si.game.layout", "si.game.panel"):
                children = []
                for edge in edges:
                    if str(edge.get("to")) != str(nid):
                        continue
                    src = by_id_results.get(edge.get("from"))
                    if src and src.get("result") is not None:
                        children.append(src.get("result"))
                result = {"kind": "layout" if ntype == "si.game.layout" else "panel",
                          "direction": str(cfg.get("direction") or "grid"),
                          "columns": int(cfg.get("columns") or 4),
                          "gap": int(cfg.get("gap") or 10),
                          "style": cfg.get("style") or {},
                          "children": children}
                row = {"id": nid, "type": ntype, "ok": True, "result": result}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.game.audio":
                up = _upstream_map(nid, edges, by_id_results)
                src = ((up.get("audio") or {}).get("result") or {})
                try:
                    _volume = max(0.0, min(1.0, float(cfg.get("volume", 0.7))))
                except Exception:
                    _volume = 0.7
                _loop = str(cfg.get("loop", True)).strip().lower() not in ("0", "false", "no", "off")
                audio = {"kind": "audio", "loop": _loop, "volume": _volume}
                if isinstance(src, dict):
                    for _key in ("artifact_id", "format"):
                        if src.get(_key):
                            audio[_key] = src[_key]
                row = {"id": nid, "type": ntype, "ok": True, "result": audio}
                by_id_results[nid] = row
                results.append(row)
                continue
            if ntype == "si.game.root":
                up = _upstream_map(nid, edges, by_id_results)
                theme = ((up.get("theme") or {}).get("result") or
                         {"kind": "palette", "colors": {"background": "#eef9ff", "surface": "#ffffff",
                                                       "text": "#173b54", "accent": "#38a3d1"}})
                layout = ((up.get("layout") or {}).get("result") or
                          {"kind": "layout", "direction": "grid", "columns": 4, "gap": 10, "children": []})
                nav = ((up.get("nav") or {}).get("result") or {"kind": "nav", "items": []})
                audio = ((up.get("audio") or {}).get("result") or {})
                audio_out = {}
                if isinstance(audio, dict) and audio.get("artifact_id"):
                    try:
                        _volume = max(0.0, min(1.0, float(audio.get("volume", 0.7))))
                    except Exception:
                        _volume = 0.7
                    _loop = str(audio.get("loop", True)).strip().lower() not in ("0", "false", "no", "off")
                    audio_out = {"artifact_id": str(audio.get("artifact_id") or ""),
                                 "format": str(audio.get("format") or ""),
                                 "loop": _loop, "volume": _volume}
                row = {"id": nid, "type": ntype, "ok": True,
                       "result": {"kind": "game", "title": str(cfg.get("title") or "云宠战役"),
                                  "theme": theme, "layout": layout, "nav": nav,
                                  **({"audio": audio_out} if audio_out else {})}}
                by_id_results[nid] = row
                results.append(row)
                continue
            results.append({"id": nid, "type": ntype, "ok": True, "skipped": True})
    except Exception as exc:
        _fatal_id = str(locals().get("nid") or "")
        _fatal_type = str(locals().get("ntype") or "")
        status = "partial" if any(isinstance(x, dict) and x.get("ok") for x in results) else "failed"
        results.append({"id": _fatal_id, "type": _fatal_type, "ok": False,
                        "error": str(exc)[:300], "fatal": True})
    with db_cursor(commit=True) as cur:
        for r in results:
            if r.get("id"):
                cur.execute("INSERT INTO node_graph_results(graph_uid,node_id,run_id,status,result_json,cache_key,updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(graph_uid,node_id) DO UPDATE SET run_id=excluded.run_id,status=excluded.status,result_json=excluded.result_json,cache_key=excluded.cache_key,updated_at=excluded.updated_at",
                            (graph_uid, str(r.get("id")), run_id, "ok" if r.get("ok") else "failed", json.dumps(r, ensure_ascii=False), str(cache_keys.get(str(r.get("id"))) or ""), _now()))
    if charged:
        from core.services import credit_ledger_service as _ledger
        with db_cursor(commit=True) as cur:
            if status == "completed":
                _ledger.settle_cur(cur, "graph_run:" + run_id, "platform:pool", cost, "graph_run", run_id, "graph_run_settle:" + run_id)
            else:
                _ledger.refund_cur(cur, "graph_run:" + run_id, "user:" + str(int(user_id)), cost, "graph_run", run_id, "graph_run_refund:" + run_id)
            _ledger.sync_user_projection_cur(cur, int(user_id))
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE node_graph_runs SET status=?,result_json=?,finished_at=? WHERE run_id=?", (status, json.dumps(results, ensure_ascii=False), _now(), run_id))
    return {"graph_uid": graph_uid, "run_id": run_id, "status": status, "results": results,
            "charged": cost if charged else 0,
            "cached_count": sum(1 for x in results if isinstance(x, dict) and x.get("cached"))}


def list_runs(user_id: int, graph_uid: str, limit: int = 20) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT * FROM node_graph_runs WHERE user_id=? AND graph_uid=? ORDER BY id DESC LIMIT ?", (int(user_id), graph_uid, int(limit)))
        return [dict(r) for r in cur.fetchall()]


def get_run(user_id: int, run_id: str) -> dict | None:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT * FROM node_graph_runs WHERE user_id=? AND run_id=?", (int(user_id), run_id))
        r = cur.fetchone()
        return dict(r) if r else None


def get_results(graph_uid: str) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT * FROM node_graph_results WHERE graph_uid=? ORDER BY updated_at DESC", (graph_uid,))
        return [dict(r) for r in cur.fetchall()]
