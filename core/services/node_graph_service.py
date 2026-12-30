"""Node graph storage and validation."""
from __future__ import annotations

import json
import secrets
import time

from core.db import db_cursor, _ensure_column
from core.services import node_catalog_service, node_spec_service


def _default_node_config(node_type: str) -> dict:
    """Safe defaults for nodes that can run without external files.

    A newly-created score node otherwise has no config and fails every graph
    run with "requires config.score". Keep the default valid under
    music_service.validate_score: one empty track is enough to be runnable and
    later editable in the Node Editor.
    """
    if node_type == "si.music.score":
        return {
            "score": {
                "tempo": 120,
                "tuning": 440,
                "tracks": [{"id": "melody", "instrument": "sine", "notes": []}],
            }
        }
    if node_type == "si.color.palette":
        return {"colors": {"background": "#eef9ff", "surface": "#ffffff", "text": "#173b54", "accent": "#38a3d1"}}
    if node_type == "si.color.value":
        return {"value": "#38a3d1"}
    if node_type == "si.color.mix":
        return {"weight": 0.5}
    if node_type == "si.game.root":
        return {"title": "云宠战役"}
    if node_type == "si.game.layout":
        return {"direction": "grid", "columns": 4, "gap": 10}
    if node_type == "si.game.panel":
        return {}
    if node_type == "si.game.text":
        return {"text": "云宠"}
    if node_type == "si.game.image":
        return {"path": ""}
    if node_type == "si.game.button":
        return {"label": "按钮"}
    if node_type == "si.game.nav":
        return {"items": [{"label": "基地", "action": "base"}]}
    if node_type == "si.game.station":
        return {"facility_type": "补给站"}
    if node_type == "si.game.audio":
        return {"loop": True, "volume": 0.7}
    return {}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_graphs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                graph_uid TEXT UNIQUE NOT NULL,
                owner_sases_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                graph_json TEXT NOT NULL DEFAULT '{}',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        _ensure_column(cur, "node_graphs", "conversation_id", "INTEGER")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_graph_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                graph_uid TEXT NOT NULL,
                owner_sases_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                graph_json TEXT NOT NULL DEFAULT '{}',
                source TEXT NOT NULL DEFAULT '',
                label TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE (graph_uid, version)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_node_graph_versions_graph ON node_graph_versions(graph_uid, version)")
        cur.execute("SELECT graph_uid, owner_sases_id, name, description, status, graph_json, version, updated_at FROM node_graphs")
        for row in cur.fetchall():
            cur.execute(
                "INSERT OR IGNORE INTO node_graph_versions(graph_uid, owner_sases_id, version, name, description, status, graph_json, source, label, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (row["graph_uid"], row["owner_sases_id"], int(row["version"] or 1), row["name"] or "",
                 row["description"] or "", row["status"] or "draft", row["graph_json"] or "{}", "legacy", "", row["updated_at"] or _now()),
            )


def _row(r) -> dict:
    d = dict(r)
    try:
        d["graph"] = json.loads(d.pop("graph_json", "{}") or "{}")
    except Exception:
        d["graph"] = {}
    return d


def _snapshot(cur, owner_sases_id, graph_uid, version, name, description, status, graph_json, source="", label=""):
    cur.execute(
        "INSERT OR IGNORE INTO node_graph_versions(graph_uid, owner_sases_id, version, name, description, status, graph_json, source, label, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (graph_uid, owner_sases_id, int(version), name or "", description or "", status or "draft",
         graph_json or "{}", source or "", label or "", _now()),
    )


def _snapshot_current(owner_sases_id, graph_uid, source="", label=""):
    # Callers have already ensured the schema. Read the committed graph directly so
    # ensure_schema's legacy backfill cannot pre-empt this explicit snapshot.
    with db_cursor() as cur:
        row = cur.execute(
            "SELECT name,description,status,graph_json,version FROM node_graphs WHERE graph_uid=? AND owner_sases_id=?",
            (graph_uid, owner_sases_id),
        ).fetchone()
    if not row:
        return
    with db_cursor(commit=True) as cur:
        _snapshot(cur, owner_sases_id, graph_uid, int(row["version"] or 1), row["name"] or "",
                  row["description"] or "", row["status"] or "draft", row["graph_json"] or "{}", source, label)


PORT_TYPES = node_spec_service.PORT_TYPES

# These nodes consume an arbitrary number of edges on the same input slot.
MULTI_INPUT_NODES = {"si.media.audio.concat", "si.media.video.concat", "si.group", "si.game.layout", "si.game.panel"}


def _port_defs(ntype: str, direction: str) -> list[dict]:
    return node_spec_service.ports_for(ntype).get(direction) or []


def _resolve_slot(ports: list[dict], value, direction: str) -> str:
    names = [str(p.get("name") or p.get("type") or "") for p in ports]
    if not names:
        return str(value or ("out" if direction == "out" else "in"))
    raw = str(value or "").strip()
    defaults = ("out", "in", "")
    if raw in defaults:
        return names[0]
    if raw not in names:
        raise ValueError("unknown " + direction + " slot: " + raw)
    return raw


def _slot_type(ports: list[dict], slot: str) -> str:
    for p in ports:
        if str(p.get("name") or p.get("type") or "") == slot:
            return str(p.get("type") or "")
    return ""


def _slot_multiple(ports: list[dict], slot: str) -> bool:
    for p in ports:
        if str(p.get("name") or p.get("type") or "") == slot:
            return bool(p.get("multiple"))
    return False

def _group_input_ports(node: dict) -> list[dict]:
    """Expose configured group inputs while preserving legacy any edges."""
    cfg = node.get("config") or {}
    input_map = cfg.get("input_map") if isinstance(cfg, dict) else None
    if not isinstance(input_map, list) or not input_map:
        return []
    ports = []
    for i, spec in enumerate(input_map):
        if isinstance(spec, dict):
            name = spec.get("field") or spec.get("name") or ("in" + str(i))
        else:
            name = spec or ("in" + str(i))
        ports.append({"name": str(name), "type": "any"})
    return ports


def _group_output_ports(node: dict) -> list[dict]:
    """Expose configured group outputs; legacy single output remains 'any'."""
    cfg = node.get("config") or {}
    output_map = cfg.get("output_map") if isinstance(cfg, dict) else None
    if not isinstance(output_map, list) or not output_map:
        return []
    ports = []
    for i, spec in enumerate(output_map):
        if isinstance(spec, dict):
            name = spec.get("port") or spec.get("name") or spec.get("field") or ("out" + str(i))
        else:
            name = spec or ("out" + str(i))
        ports.append({"name": str(name), "type": "any"})
    return ports




def _group_cycle(owner_sases_id: str, graph_uid: str, graph: dict, stack=None) -> bool:
    stack = set(stack or ())
    if graph_uid in stack:
        return True
    stack.add(graph_uid)
    for n in (graph or {}).get("nodes", []) or []:
        if str(n.get("node_type") or "") != "si.group":
            continue
        ref = str((n.get("config") or {}).get("graph_uid") or "").strip()
        if not ref:
            continue
        if ref == graph_uid:
            return True
        try:
            ref_graph = get_graph(owner_sases_id, ref)
        except Exception:
            ref_graph = None
        if ref_graph and _group_cycle(owner_sases_id, ref, ref_graph.get("graph") or {}, stack):
            return True
    return False


MAX_LAYERS = 100
LAYER_ID_MAX = 64
LAYER_NAME_MAX = 80
LAYER_COLOR_MAX = 32


def _clean_layers(raw) -> list[dict]:
    """Validate optional canvas layers. Returns [] for explicit empty list."""
    if not isinstance(raw, list):
        raise ValueError("invalid layers")
    if len(raw) > MAX_LAYERS:
        raise ValueError("too many layers")
    out = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("invalid layer")
        lid = str(item.get("id") or "").strip()
        if not lid or len(lid) > LAYER_ID_MAX:
            raise ValueError("invalid layer id")
        if lid in seen:
            raise ValueError("duplicate layer id: " + lid)
        seen.add(lid)
        name = item.get("name")
        name = "" if name is None else str(name)
        if len(name) > LAYER_NAME_MAX:
            raise ValueError("layer name too long")
        color = item.get("color")
        color = "" if color is None else str(color)
        if len(color) > LAYER_COLOR_MAX:
            raise ValueError("layer color too long")
        visible = item.get("visible", True)
        locked = item.get("locked", False)
        if not isinstance(visible, bool) or not isinstance(locked, bool):
            raise ValueError("layer visible/locked must be boolean")
        out.append({"id": lid, "name": name, "visible": visible, "locked": locked, "color": color})
    return out


MAX_TRACKS = 200
MAX_KEYFRAMES = 2000
TRACK_ID_MAX = 64
TRACK_PROPERTY_MAX = 64
EASING_MAX = 32
TIMELINE_FPS_DEFAULT = 30
TIMELINE_FPS_MAX = 240
TIMELINE_DURATION_DEFAULT = 10
TIMELINE_DURATION_MAX = 3600


def _clean_timeline(raw, node_ids: set) -> dict:
    """Validate optional graph timeline. Returns normalized dict."""
    if not isinstance(raw, dict):
        raise ValueError("invalid timeline")
    fps = raw.get("fps", TIMELINE_FPS_DEFAULT)
    if fps is None:
        fps = TIMELINE_FPS_DEFAULT
    if isinstance(fps, bool) or not isinstance(fps, (int, float)):
        raise ValueError("invalid timeline fps")
    fps = float(fps)
    if not (0 < fps <= TIMELINE_FPS_MAX):
        raise ValueError("invalid timeline fps")
    duration = raw.get("duration", TIMELINE_DURATION_DEFAULT)
    if duration is None:
        duration = TIMELINE_DURATION_DEFAULT
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        raise ValueError("invalid timeline duration")
    duration = float(duration)
    if not (0 < duration <= TIMELINE_DURATION_MAX):
        raise ValueError("invalid timeline duration")
    loop = raw.get("loop", False)
    if loop is None:
        loop = False
    if not isinstance(loop, bool):
        raise ValueError("timeline loop must be boolean")
    raw_tracks = raw.get("tracks")
    if raw_tracks is None:
        raw_tracks = []
    if not isinstance(raw_tracks, list):
        raise ValueError("invalid timeline tracks")
    if len(raw_tracks) > MAX_TRACKS:
        raise ValueError("too many timeline tracks")
    out_tracks = []
    seen_tracks = set()
    for item in raw_tracks:
        if not isinstance(item, dict):
            raise ValueError("invalid timeline track")
        tid = str(item.get("id") or "").strip()
        if not tid or len(tid) > TRACK_ID_MAX:
            raise ValueError("invalid track id")
        if tid in seen_tracks:
            raise ValueError("duplicate track id: " + tid)
        seen_tracks.add(tid)
        nid = str(item.get("node_id") or "").strip()
        if not nid or nid not in node_ids:
            raise ValueError("unknown track node_id: " + nid)
        prop = str(item.get("property") or "").strip()
        if not prop or len(prop) > TRACK_PROPERTY_MAX:
            raise ValueError("invalid track property")
        raw_kfs = item.get("keyframes")
        if raw_kfs is None:
            raw_kfs = []
        if not isinstance(raw_kfs, list):
            raise ValueError("invalid keyframes")
        if len(raw_kfs) > MAX_KEYFRAMES:
            raise ValueError("too many keyframes")
        out_kfs = []
        for kf in raw_kfs:
            if not isinstance(kf, dict):
                raise ValueError("invalid keyframe")
            t = kf.get("time")
            if isinstance(t, bool) or not isinstance(t, (int, float)):
                raise ValueError("invalid keyframe time")
            t = float(t)
            if t < 0 or t > duration:
                raise ValueError("keyframe time out of range")
            easing = kf.get("easing")
            easing = "linear" if easing is None or str(easing).strip() == "" else str(easing).strip()
            if len(easing) > EASING_MAX:
                raise ValueError("keyframe easing too long")
            out_kfs.append({"time": t, "value": kf.get("value"), "easing": easing})
        out_kfs.sort(key=lambda k: k["time"])
        out_tracks.append({"id": tid, "node_id": nid, "property": prop, "keyframes": out_kfs})
    return {"fps": fps, "duration": duration, "loop": loop, "tracks": out_tracks}


def _prune_timeline(timeline, nodes) -> dict:
    """Drop tracks whose node_id no longer exists (used for legacy updates)."""
    if not isinstance(timeline, dict):
        return timeline
    keep_ids = set()
    for n in (nodes or []):
        if isinstance(n, dict) and str(n.get("id") or "").strip():
            keep_ids.add(str(n.get("id")).strip())
    tracks = timeline.get("tracks")
    if not isinstance(tracks, list):
        return timeline
    pruned = [t for t in tracks
              if isinstance(t, dict) and str(t.get("node_id") or "").strip() in keep_ids]
    if len(pruned) == len(tracks):
        return timeline
    out = dict(timeline)
    out["tracks"] = pruned
    return out


def validate_graph(owner_sases_id: str, graph: dict, graph_uid: str = "", allow_empty: bool = False) -> dict:
    if not isinstance(graph, dict):
        raise ValueError("graph must be an object")
    has_layers_field = "layers" in graph and graph.get("layers") is not None
    layers = _clean_layers(graph.get("layers")) if has_layers_field else None
    layer_ids = {l["id"] for l in (layers or [])}
    has_timeline_field = "timeline" in graph and graph.get("timeline") is not None
    nodes = graph.get("nodes")
    if nodes is None and allow_empty:
        nodes = []
    if not isinstance(nodes, list) or (not nodes and not allow_empty):
        raise ValueError("graph.nodes required")
    if len(nodes) > 100:
        raise ValueError("too many nodes")
    seen = set()
    out_nodes = []
    has_node_layer = False
    for n in nodes:
        if not isinstance(n, dict):
            raise ValueError("invalid node")
        nid = str(n.get("id") or "").strip()
        ntype = str(n.get("node_type") or "").strip()
        if not nid or nid in seen:
            raise ValueError("duplicate or empty node id")
        seen.add(nid)
        cat = node_catalog_service.get_node(ntype)
        if not cat:
            raise ValueError("unknown node_type: " + ntype)
        if cat.get("scope") != "official" and cat.get("owner_sases_id") != owner_sases_id:
            raise ValueError("node not owned: " + ntype)
        x = float(n.get("x", 0) or 0)
        y = float(n.get("y", 0) or 0)
        z = float(n.get("z", 0) or 0)
        cfg = _default_node_config(ntype)
        cfg.update(n.get("config") or {})
        out_node = {"id": nid, "node_type": ntype, "x": x, "y": y, "z": z, "config": cfg}
        raw_layer = n.get("layer_id")
        if raw_layer is not None and str(raw_layer).strip() != "":
            lid = str(raw_layer).strip()
            if layers is None or lid not in layer_ids:
                raise ValueError("unknown layer_id: " + lid)
            out_node["layer_id"] = lid
            has_node_layer = True
        out_nodes.append(out_node)
    type_by_id = {str(n["id"]): str(n["node_type"]) for n in out_nodes}
    node_by_id = {str(n["id"]): n for n in out_nodes}
    timeline = _clean_timeline(graph.get("timeline"), set(node_by_id)) if has_timeline_field else None
    if timeline is not None and timeline["tracks"] and not out_nodes:
        raise ValueError("timeline tracks require nodes")
    if graph_uid and _group_cycle(owner_sases_id, str(graph_uid), {"nodes": out_nodes}):
        raise ValueError("group cycle detected")
    edges = graph.get("edges") or []
    if not isinstance(edges, list) or len(edges) > 200:
        raise ValueError("invalid edges")
    out_edges = []
    used_inputs = set()
    for e in edges:
        if not isinstance(e, dict):
            raise ValueError("invalid edge")
        a = str(e.get("from") or "").strip()
        b = str(e.get("to") or "").strip()
        if a not in seen or b not in seen or a == b:
            raise ValueError("invalid edge endpoint")
        if type_by_id[a] == "si.group":
            dynamic_out = _group_output_ports(node_by_id.get(a) or {})
            out_ports = dynamic_out if dynamic_out else _port_defs(type_by_id[a], "out")
        else:
            out_ports = _port_defs(type_by_id[a], "out")
        in_ports = _port_defs(type_by_id[b], "in")
        is_group = type_by_id.get(b) == "si.group"
        if is_group:
            dynamic_ports = _group_input_ports(node_by_id.get(b) or {})
            if dynamic_ports:
                in_ports = dynamic_ports
        from_slot = _resolve_slot(out_ports, e.get("from_port"), "out")
        raw_to = str(e.get("to_port") or "").strip()
        if is_group and raw_to in ("", "in", "any"):
            to_slot = "any"
        else:
            to_slot = _resolve_slot(in_ports, e.get("to_port"), "in")
        allow_multi = _slot_multiple(in_ports, to_slot) or type_by_id.get(b) in MULTI_INPUT_NODES
        if (b, to_slot) in used_inputs and not allow_multi:
            raise ValueError("input slot already connected: " + b + "." + to_slot)
        used_inputs.add((b, to_slot))
        out_type = _slot_type(out_ports, from_slot)
        in_type = _slot_type(in_ports, to_slot)
        _compat = out_type == in_type or out_type == "any" or in_type == "any" or {out_type, in_type} <= {"score", "midi", "project"} or (out_type == "image" and in_type == "mask")
        if out_type and in_type and not _compat:
            raise ValueError("port type mismatch: " + out_type + " -> " + in_type)
        out_edges.append({"from": a, "to": b, "from_slot": from_slot, "to_slot": to_slot,
                          "from_port": from_slot, "to_port": to_slot})
    out = {"schema_version": 3 if (layers is not None or has_node_layer or timeline is not None) else 2,
           "nodes": out_nodes, "edges": out_edges}
    if layers is not None:
        out["layers"] = layers
    if timeline is not None:
        out["timeline"] = timeline
    return out



def _clean_graph(owner_sases_id: str, graph: dict, graph_uid: str = "", allow_empty: bool = False) -> dict:
    """Validate a graph, keeping layers/timeline and allowing layer-only empty graphs."""
    if not isinstance(graph, dict):
        raise ValueError("graph must be an object")
    has_layers = "layers" in graph and graph.get("layers") is not None
    has_timeline = "timeline" in graph and graph.get("timeline") is not None
    nodes = graph.get("nodes")
    if nodes is None and allow_empty:
        nodes = []
    if not isinstance(nodes, list):
        raise ValueError("graph.nodes required")
    if not nodes and not allow_empty:
        if has_layers or has_timeline:
            raise ValueError("graph.nodes required")
        return {"schema_version": 2, "nodes": [], "edges": []}
    return validate_graph(owner_sases_id, graph, graph_uid=graph_uid, allow_empty=allow_empty)


def create_graph(owner_sases_id: str, name: str, description: str = "", graph: dict | None = None) -> dict:
    ensure_schema()
    graph = graph or {}
    clean = _clean_graph(owner_sases_id, graph, allow_empty=True)
    uid = "g_" + secrets.token_hex(8)
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO node_graphs(graph_uid,owner_sases_id,name,description,status,graph_json,version,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (uid, owner_sases_id, name or "未命名图", description or "", "draft", json.dumps(clean, ensure_ascii=False), 1, _now(), _now()))
    try:
        from core.services import scene_object_service
        scene_object_service.sync_graph(owner_sases_id, uid, clean)
    except Exception:
        pass
    _snapshot_current(owner_sases_id, uid, "create", "initial")
    return get_graph(owner_sases_id, uid) or {}


def list_graphs(owner_sases_id: str) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT * FROM node_graphs WHERE owner_sases_id=? ORDER BY updated_at DESC", (owner_sases_id,))
        return [_row(r) for r in cur.fetchall()]


def get_graph(owner_sases_id: str, graph_uid: str) -> dict | None:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT * FROM node_graphs WHERE graph_uid=? AND owner_sases_id=?", (graph_uid, owner_sases_id))
        r = cur.fetchone()
        if not r:
            return None
        g = _row(r)
        graph = g.get("graph") or {}
        if graph.get("nodes") or graph.get("layers") is not None or graph.get("timeline") is not None:
            try:
                g["graph"] = validate_graph(owner_sases_id, graph, graph_uid=graph_uid, allow_empty=True)
            except Exception:
                pass
        elif not graph.get("schema_version"):
            g["graph"] = {"schema_version": 2, "nodes": [], "edges": []}
        return g


def update_graph(owner_sases_id: str, graph_uid: str, fields: dict) -> dict:
    g = get_graph(owner_sases_id, graph_uid)
    if not g:
        raise KeyError("not found")
    graph = fields.get("graph", g.get("graph") or {})
    if not isinstance(graph, dict):
        raise ValueError("graph must be an object")
    if "layers" not in graph or graph.get("layers") is None:
        # Legacy clients omit layers: keep the layers already stored on the graph.
        existing = (g.get("graph") or {}).get("layers")
        if existing is not None:
            graph = dict(graph)
            graph["layers"] = existing
    if "timeline" not in graph:
        # Legacy clients omit timeline: keep the stored timeline, but drop tracks
        # that reference nodes this update removed so old clients can delete nodes.
        existing_tl = (g.get("graph") or {}).get("timeline")
        if existing_tl is not None:
            graph = dict(graph)
            graph["timeline"] = _prune_timeline(existing_tl, graph.get("nodes"))
    clean = _clean_graph(owner_sases_id, graph, graph_uid=graph_uid, allow_empty=True)
    name = str(fields.get("name", g.get("name") or ""))
    description = str(fields.get("description", g.get("description") or ""))
    status = str(fields.get("status", g.get("status") or "draft"))
    if status not in ("draft", "published"):
        raise ValueError("invalid status")
    _source = str(fields.get("_source") or "update")
    _label = str(fields.get("_label") or "")
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE node_graphs SET name=?,description=?,status=?,graph_json=?,version=version+1,updated_at=? WHERE graph_uid=? AND owner_sases_id=?",
                    (name, description, status, json.dumps(clean, ensure_ascii=False), _now(), graph_uid, owner_sases_id))
    try:
        from core.services import scene_object_service
        scene_object_service.sync_graph(owner_sases_id, graph_uid, clean)
    except Exception:
        pass
    _snapshot_current(owner_sases_id, graph_uid, _source, _label)
    return get_graph(owner_sases_id, graph_uid) or {}


def delete_graph(owner_sases_id: str, graph_uid: str) -> None:
    if not get_graph(owner_sases_id, graph_uid):
        raise KeyError("not found")
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM node_graphs WHERE graph_uid=? AND owner_sases_id=?", (graph_uid, owner_sases_id))
        cur.execute("DELETE FROM node_graph_versions WHERE graph_uid=? AND owner_sases_id=?", (graph_uid, owner_sases_id))
    try:
        from core.services import scene_object_service
        scene_object_service.delete_for_graph(owner_sases_id, graph_uid)
    except Exception:
        pass


class VersionConflict(Exception):
    pass


def apply_patch(owner_sases_id: str, graph_uid: str, base_version: int, ops: list) -> dict:
    g = get_graph(owner_sases_id, graph_uid)
    if not g:
        raise KeyError("not found")
    if int(base_version) != int(g.get("version") or 0):
        raise VersionConflict("graph version conflict")
    graph = g.get("graph") or {}
    nodes = [dict(n) for n in (graph.get("nodes") or [])]
    edges = [dict(e) for e in (graph.get("edges") or [])]
    by_id = {str(n["id"]): n for n in nodes}
    for op in ops or []:
        if not isinstance(op, dict):
            raise ValueError("invalid op")
        kind = str(op.get("op") or "")
        if kind == "add_node":
            nid = str(op.get("id") or "").strip()
            if not nid or nid in by_id:
                raise ValueError("duplicate or empty node id")
            ntype = str(op.get("node_type") or "").strip()
            cat = node_catalog_service.get_node(ntype)
            if not cat:
                raise ValueError("unknown node_type: " + ntype)
            if cat.get("scope") != "official" and cat.get("owner_sases_id") != owner_sases_id:
                raise ValueError("node not owned: " + ntype)
            n = {"id": nid, "node_type": ntype, "x": float(op.get("x", 0) or 0),
                 "y": float(op.get("y", 0) or 0), "z": float(op.get("z", 0) or 0),
                 "config": _default_node_config(ntype)}
            n["config"].update(op.get("config") or {})
            if op.get("layer_id") is not None and str(op.get("layer_id")).strip() != "":
                n["layer_id"] = str(op.get("layer_id")).strip()
            nodes.append(n); by_id[nid] = n
        elif kind in ("move", "update_node"):
            nid = str(op.get("id") or "")
            if nid not in by_id:
                raise ValueError("node not found: " + nid)
            for key in ("x", "y", "z"):
                if key in op:
                    by_id[nid][key] = float(op[key] or 0)
            if kind == "update_node" and "config" in op:
                by_id[nid]["config"] = op.get("config") or {}
            if kind == "update_node" and "layer_id" in op:
                raw_layer = op.get("layer_id")
                if raw_layer is None or str(raw_layer).strip() == "":
                    by_id[nid].pop("layer_id", None)
                else:
                    by_id[nid]["layer_id"] = str(raw_layer).strip()
        elif kind == "remove":
            nid = str(op.get("id") or "")
            if nid not in by_id:
                raise ValueError("node not found: " + nid)
            nodes = [n for n in nodes if str(n["id"]) != nid]
            by_id.pop(nid, None)
            edges = [e for e in edges if str(e.get("from")) != nid and str(e.get("to")) != nid]
        elif kind == "connect":
            a, b = str(op.get("from") or ""), str(op.get("to") or "")
            if a not in by_id or b not in by_id or a == b:
                raise ValueError("invalid edge endpoint")
            if any(str(e.get("from")) == a and str(e.get("to")) == b for e in edges):
                raise ValueError("edge already exists")
            edges.append({"from": a, "to": b, "from_port": str(op.get("from_port") or "out"), "to_port": str(op.get("to_port") or "in")})
        elif kind == "disconnect":
            a, b = str(op.get("from") or ""), str(op.get("to") or "")
            edges = [e for e in edges if not (str(e.get("from")) == a and str(e.get("to")) == b)]
        else:
            raise ValueError("unknown op: " + kind)
    patched = {"nodes": nodes, "edges": edges}
    if graph.get("layers") is not None:
        patched["layers"] = graph.get("layers")
    if graph.get("timeline") is not None:
        # Drop tracks that referenced nodes removed by this patch.
        patched["timeline"] = _prune_timeline(graph.get("timeline"), nodes)
    clean = _clean_graph(owner_sases_id, patched, graph_uid=graph_uid, allow_empty=True)
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE node_graphs SET graph_json=?,version=version+1,updated_at=? WHERE graph_uid=? AND owner_sases_id=?",
                    (json.dumps(clean, ensure_ascii=False), _now(), graph_uid, owner_sases_id))
    try:
        from core.services import scene_object_service
        scene_object_service.sync_graph(owner_sases_id, graph_uid, clean)
    except Exception:
        pass
    _snapshot_current(owner_sases_id, graph_uid, "patch", "")
    return get_graph(owner_sases_id, graph_uid) or {}

def list_versions(owner_sases_id: str, graph_uid: str) -> list[dict]:
    ensure_schema()
    if not get_graph(owner_sases_id, graph_uid):
        raise KeyError("not found")
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT version,name,description,status,source,label,created_at,graph_json FROM node_graph_versions "
            "WHERE graph_uid=? AND owner_sases_id=? ORDER BY version DESC", (graph_uid, owner_sases_id),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            g = json.loads(d.pop("graph_json", "{}") or "{}")
            d["node_count"] = len(g.get("nodes") or [])
            d["edge_count"] = len(g.get("edges") or [])
        except Exception:
            d["node_count"] = 0; d["edge_count"] = 0
        out.append(d)
    return out


def get_version(owner_sases_id: str, graph_uid: str, version: int) -> dict | None:
    ensure_schema()
    if not get_graph(owner_sases_id, graph_uid):
        raise KeyError("not found")
    with db_cursor() as cur:
        row = cur.execute(
            "SELECT * FROM node_graph_versions WHERE graph_uid=? AND owner_sases_id=? AND version=?",
            (graph_uid, owner_sases_id, int(version)),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["graph"] = json.loads(d.pop("graph_json", "{}") or "{}")
    except Exception:
        d["graph"] = {}
    return d


def delete_version(owner_sases_id: str, graph_uid: str, version: int) -> None:
    """Delete one historical snapshot; never delete the current or last snapshot."""
    g = get_graph(owner_sases_id, graph_uid)
    if not g:
        raise KeyError("not found")
    if int(version) == int(g.get("version") or 0):
        raise ValueError("cannot delete current version")
    with db_cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM node_graph_versions WHERE graph_uid=? AND owner_sases_id=?",
                    (graph_uid, owner_sases_id))
        row = cur.fetchone()
        total = int(row[0] if not isinstance(row, dict) else row["COUNT(*)"])
    if total <= 1:
        raise ValueError("cannot delete last version")
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM node_graph_versions WHERE graph_uid=? AND owner_sases_id=? AND version=?",
                    (graph_uid, owner_sases_id, int(version)))
        if cur.rowcount == 0:
            raise KeyError("version not found")


def restore_version(owner_sases_id: str, graph_uid: str, version: int) -> dict:
    snap = get_version(owner_sases_id, graph_uid, version)
    if not snap:
        raise KeyError("version not found")
    return update_graph(owner_sases_id, graph_uid, {
        "name": snap.get("name") or "",
        "description": snap.get("description") or "",
        "status": snap.get("status") or "draft",
        "graph": snap.get("graph") or {},
        "_source": "restore",
        "_label": "restore v" + str(version),
    })

