"""Signed Wisdom scene snapshot export/import.

This is the local-first sync path for scene projections. It deliberately
keeps the snapshot transport small and explicit: a signed JSON envelope can
be moved by file, LAN, or a later Hive replication layer.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

SCHEMA = "sases-wisdom-snapshot-v1"
MAX_SCENES = 5000


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _sign_identity():
    from core.node import identity
    from core.services import node_identity_service

    ident = node_identity_service.ensure_identity(Path(os.getcwd()))
    node_id = str(ident.get("node_id") or "")
    if not node_id:
        raise ValueError("node identity is unavailable")
    return node_id, identity


def _scene_fields(row: dict) -> dict:
    return {
        "graph_uid": str(row.get("graph_uid") or ""),
        "node_id": str(row.get("node_id") or ""),
        "node_uid": str(row.get("node_uid") or ""),
        "layer_id": str(row.get("layer_id") or "default"),
        "x": float(row.get("x") or 0),
        "y": float(row.get("y") or 0),
        "z": float(row.get("z") or 0),
        "visible_in_wisdom": bool(row.get("visible_in_wisdom", True)),
        "visible_in_editor": bool(row.get("visible_in_editor", True)),
    }


def _map_projection(owner_sases_id: str) -> dict:
    """Read-only desktop map data projection for the phone's Wisdom map."""
    from core.db import db_cursor
    from . import base_service, pet_service, yunchong_service

    with db_cursor() as cur:
        row = cur.execute("SELECT id,credits FROM users WHERE sases_id=?", (owner_sases_id,)).fetchone()
    if not row:
        return {}
    user_id = int(row["id"])
    return {
        "tasks": yunchong_service.list_user_tasks(user_id)[:24],
        "facilities": base_service.list_facilities(user_id)[:4],
        "pets": pet_service.list_user_pets(user_id, limit=4),
        "refresh": yunchong_service.get_refresh_info(user_id),
        "credits": float(row["credits"] if row["credits"] is not None else 0),
        "source": "desktop",
    }


def export_snapshot(owner_sases_id: str) -> dict:
    """Export the local scene projection plus signed graph metadata."""
    from . import node_asset_store, node_graph_service, scene_object_service

    owner = str(owner_sases_id or "").strip()
    if not owner:
        raise ValueError("owner_sases_id required")
    scenes = []
    for row in scene_object_service.list_objects(owner, include_unpublished=True):
        if not row.get("visible_in_wisdom", True):
            continue
        scenes.append(_scene_fields(row))
    graph_rows = []
    for row in node_graph_service.list_graphs(owner):
        graph_rows.append({
            "graph_uid": str(row.get("graph_uid") or ""),
            "name": str(row.get("name") or ""),
            "description": str(row.get("description") or ""),
            "status": str(row.get("status") or "draft"),
            "version": int(row.get("version") or 1),
            "updated_at": str(row.get("updated_at") or ""),
            "graph": row.get("graph") if isinstance(row.get("graph"), dict) else {},
        })
    assets = []
    for asset in node_asset_store.list_for(owner):
        if str(asset.get("owner_sases_id") or "") != owner:
            continue
        assets.append({
            "node_uid": str(asset.get("node_uid") or ""),
            "scope": str(asset.get("scope") or "user"),
            "title": str(asset.get("title") or ""),
            "visibility": str(asset.get("visibility") or "private"),
            "version": int(asset.get("version") or 1),
            "content_hash": str(asset.get("content_hash") or ""),
            "signature": str(asset.get("signature") or ""),
            "availability": str(asset.get("availability") or "local"),
            "published": bool(asset.get("published")),
            "node_type": str(asset.get("node_type") or ""),
            "config_json": str(asset.get("config_json") or "{}"),
            "locked": bool(asset.get("locked")),
            "editable": bool(asset.get("editable", True)),
            "derived_from": str(asset.get("derived_from") or ""),
        })
    payload = {
        "schema": SCHEMA,
        "source_owner_sases_id": owner,
        "graphs": graph_rows,
        "scene_objects": scenes,
        "node_assets": assets,
        "map": _map_projection(owner),
    }
    payload["revision"] = hashlib.sha256(_canonical({
        "schema": payload["schema"],
        "source_owner_sases_id": payload["source_owner_sases_id"],
        "graphs": payload["graphs"],
        "scene_objects": payload["scene_objects"],
        "node_assets": payload["node_assets"],
    })).hexdigest()
    payload["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    node_id, identity = _sign_identity()
    return {
        "snapshot": payload,
        "node_id": node_id,
        "public_key": identity.get_public_key_b64(node_id),
        "signature": identity.sign(node_id, _canonical(payload)),
    }


def record_snapshot_event(owner_sases_id: str, envelope: dict) -> dict:
    """Write a Hive event for a changed Wisdom snapshot."""
    from . import hive_event_service

    payload = envelope.get("snapshot") if isinstance(envelope, dict) else {}
    revision = str((payload or {}).get("revision") or "")
    if not revision:
        return {"ok": False, "error": "snapshot revision required"}
    event_id = "wisdom_snapshot:" + str(owner_sases_id) + ":" + revision
    event = {
        "event_id": event_id,
        "idempotency_key": event_id,
        "aggregate_type": "wisdom_snapshot",
        "aggregate_id": str(owner_sases_id),
        "sequence": int(time.time()),
        "origin_node": str(envelope.get("node_id") or ""),
        "protocol": "sases-credit-v1",
        "payload": envelope,
    }
    recorded = hive_event_service.record_event(event)
    if recorded.get("ok") and not recorded.get("duplicate"):
        try:
            hive_event_service.enqueue(event)
        except Exception:
            pass
    return recorded


def list_snapshot_events(owner_sases_id: str, after_cursor: int = 0, limit: int = 50) -> list[dict]:
    from core.db import db_cursor

    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT rowid AS cursor,event_id,payload_json,created_at FROM hive_events "
            "WHERE aggregate_type='wisdom_snapshot' AND aggregate_id=? AND rowid>? "
            "ORDER BY rowid ASC LIMIT ?",
            (str(owner_sases_id), int(after_cursor or 0), max(1, min(200, int(limit or 50)))),
        ).fetchall()
    out = []
    for row in rows:
        item = {"cursor": int(row["cursor"]), "event_id": row["event_id"],
                "created_at": row["created_at"]}
        try:
            item["payload"] = json.loads(row["payload_json"] or "{}")
        except Exception:
            item["payload"] = {}
        out.append(item)
    return out


def verify_snapshot(envelope: dict) -> dict:
    """Verify the envelope signature and return its snapshot payload."""
    from core.node import identity

    if not isinstance(envelope, dict) or not isinstance(envelope.get("snapshot"), dict):
        raise ValueError("invalid snapshot envelope")
    payload = envelope["snapshot"]
    if payload.get("schema") != SCHEMA:
        raise ValueError("unsupported snapshot schema")
    public_key = str(envelope.get("public_key") or "")
    signature = str(envelope.get("signature") or "")
    if not public_key or not signature:
        raise ValueError("snapshot signature required")
    if not identity.verify(public_key, signature, _canonical(payload)):
        raise ValueError("snapshot signature invalid")
    return payload


def import_scene_snapshot(envelope: dict, target_sases_id: str) -> dict:
    """Verify and upsert graph and scene data under a local owner."""
    from core.db import db_cursor
    from . import node_asset_store, node_graph_service, scene_object_service

    payload = verify_snapshot(envelope)
    target = str(target_sases_id or "").strip()
    if not target:
        raise ValueError("target_sases_id required")
    scenes = payload.get("scene_objects") or []
    graphs = payload.get("graphs") or []
    assets = payload.get("node_assets") or []
    if not isinstance(scenes, list) or not isinstance(graphs, list) or not isinstance(assets, list):
        raise ValueError("snapshot graphs/scene_objects/node_assets must be lists")
    if len(scenes) > MAX_SCENES or len(graphs) > MAX_SCENES:
        raise ValueError("snapshot is too large")
    node_graph_service.ensure_schema()
    node_asset_store.ensure_schema()
    scene_object_service.ensure_schema()
    node_id = str(envelope.get("node_id") or "")
    public_key = str(envelope.get("public_key") or "")
    if not node_id or not public_key:
        raise ValueError("snapshot node identity required")
    with db_cursor(commit=True) as cur:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS wisdom_sync_trust ("
            "node_id TEXT PRIMARY KEY, public_key TEXT NOT NULL, "
            "first_seen TEXT NOT NULL, last_seen TEXT NOT NULL)"
        )
        trusted = cur.execute("SELECT node_id,public_key FROM wisdom_sync_trust LIMIT 1").fetchone()
        if trusted and (str(trusted["node_id"]) != node_id or str(trusted["public_key"]) != public_key):
            raise ValueError("snapshot node is not trusted")
        if trusted:
            cur.execute("UPDATE wisdom_sync_trust SET last_seen=? WHERE node_id=?",
                        (time.strftime("%Y-%m-%dT%H:%M:%S"), node_id))
        else:
            now_trust = time.strftime("%Y-%m-%dT%H:%M:%S")
            cur.execute(
                "INSERT INTO wisdom_sync_trust(node_id,public_key,first_seen,last_seen) VALUES(?,?,?,?)",
                (node_id, public_key, now_trust, now_trust),
            )
    graphs_inserted = 0
    graphs_updated = 0
    graphs_skipped = 0
    assets_inserted = 0
    assets_updated = 0
    assets_skipped = 0
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    with db_cursor(commit=True) as cur:
        for item in graphs:
            if not isinstance(item, dict):
                graphs_skipped += 1
                continue
            uid = str(item.get("graph_uid") or "").strip()
            graph = item.get("graph")
            if not uid or not isinstance(graph, dict):
                graphs_skipped += 1
                continue
            version = int(item.get("version") or 1)
            name = str(item.get("name") or "")
            description = str(item.get("description") or "")
            status = str(item.get("status") or "draft")
            graph_json = json.dumps(graph, ensure_ascii=False)
            existing = cur.execute(
                "SELECT id,owner_sases_id FROM node_graphs WHERE graph_uid=?", (uid,)
            ).fetchone()
            if existing and str(existing["owner_sases_id"]) != target:
                graphs_skipped += 1
                continue
            if existing:
                cur.execute(
                    "UPDATE node_graphs SET name=?,description=?,status=?,graph_json=?,version=?,updated_at=? "
                    "WHERE id=?",
                    (name, description, status, graph_json, version, now, int(existing["id"])),
                )
                graphs_updated += 1
            else:
                cur.execute(
                    "INSERT INTO node_graphs(graph_uid,owner_sases_id,name,description,status,"
                    "graph_json,version,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (uid, target, name, description, status, graph_json, version, now, now),
                )
                graphs_inserted += 1
            node_graph_service._snapshot(
                cur, target, uid, version, name, description, status, graph_json,
                "wisdom_snapshot", "",
            )
        for item in assets:
            if not isinstance(item, dict):
                assets_skipped += 1
                continue
            uid = str(item.get("node_uid") or "").strip()
            scope = str(item.get("scope") or "user")
            if not uid or scope == "official":
                assets_skipped += 1
                continue
            exists = cur.execute("SELECT owner_sases_id FROM node_assets WHERE node_uid=?", (uid,)).fetchone()
            if exists and str(exists["owner_sases_id"]) not in ("", target):
                assets_skipped += 1
                continue
            cur.execute(
                "INSERT OR REPLACE INTO node_assets(node_uid,owner_sases_id,scope,title,visibility,version,"
                "content_hash,signature,availability,published,node_type,config_json,locked,editable,"
                "derived_from,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, target, scope, str(item.get("title") or ""),
                 str(item.get("visibility") or "private"), int(item.get("version") or 1),
                 str(item.get("content_hash") or ""), str(item.get("signature") or ""),
                 str(item.get("availability") or "local"), 1 if item.get("published") else 0,
                 str(item.get("node_type") or ""), str(item.get("config_json") or "{}"),
                 1 if item.get("locked") else 0, 1 if item.get("editable", True) else 0,
                 str(item.get("derived_from") or ""), now),
            )
            if exists:
                assets_updated += 1
            else:
                assets_inserted += 1
        inserted = 0
        updated = 0
        for raw in scenes:
            row = _scene_fields(raw)
            if not row["graph_uid"] or not row["node_id"]:
                continue
            exists = cur.execute(
                "SELECT id FROM scene_objects WHERE owner_sases_id=? AND graph_uid=? AND node_id=?",
                (target, row["graph_uid"], row["node_id"]),
            ).fetchone()
            if exists:
                cur.execute(
                    "UPDATE scene_objects SET node_uid=?,layer_id=?,x=?,y=?,z=?,"
                    "visible_in_wisdom=?,visible_in_editor=?,updated_at=? WHERE id=?",
                    (row["node_uid"], row["layer_id"], row["x"], row["y"], row["z"],
                     1 if row["visible_in_wisdom"] else 0, 1 if row["visible_in_editor"] else 0,
                     now, int(exists["id"])),
                )
                updated += 1
            else:
                cur.execute(
                    "INSERT INTO scene_objects(owner_sases_id,graph_uid,node_id,node_uid,layer_id,"
                    "x,y,z,visible_in_wisdom,visible_in_editor,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (target, row["graph_uid"], row["node_id"], row["node_uid"], row["layer_id"],
                     row["x"], row["y"], row["z"], 1 if row["visible_in_wisdom"] else 0,
                     1 if row["visible_in_editor"] else 0, now, now),
                )
                inserted += 1
    return {
        "ok": True,
        "source_owner_sases_id": payload.get("source_owner_sases_id") or "",
        "source_node_id": envelope.get("node_id") or "",
        "trusted_node_id": node_id,
        "scenes_inserted": inserted,
        "scenes_updated": updated,
        "graphs_inserted": graphs_inserted,
        "graphs_updated": graphs_updated,
        "graphs_skipped": graphs_skipped,
        "graphs_metadata": len(graphs),
        "assets_inserted": assets_inserted,
        "assets_updated": assets_updated,
        "assets_skipped": assets_skipped,
    }


# ---------------------------------------------------------------------------
# User-state entity push (graphs / scene_objects / node_assets)
# ---------------------------------------------------------------------------

ENTITY_COLLECTIONS = ("graphs", "scene_objects", "node_assets")
MAX_PUSH_ENTITIES = 200


def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize_graph_entity(entity: dict) -> dict:
    """Stable, owner-free projection of a graph entity for hashing."""
    entity = entity if isinstance(entity, dict) else {}
    graph = entity.get("graph")
    if isinstance(graph, str):
        try:
            graph = json.loads(graph)
        except Exception:
            graph = {}
    if not isinstance(graph, dict):
        graph = {}
    return {
        "graph_uid": str(entity.get("graph_uid") or ""),
        "name": str(entity.get("name") or ""),
        "description": str(entity.get("description") or ""),
        "status": str(entity.get("status") or "draft"),
        "graph": graph,
    }


def normalize_scene_entity(entity: dict) -> dict:
    """Stable projection of a scene object entity for hashing."""
    entity = entity if isinstance(entity, dict) else {}
    return {
        "graph_uid": str(entity.get("graph_uid") or ""),
        "node_id": str(entity.get("node_id") or ""),
        "node_uid": str(entity.get("node_uid") or ""),
        "layer_id": str(entity.get("layer_id") or "default"),
        "x": _as_float(entity.get("x"), 0.0),
        "y": _as_float(entity.get("y"), 0.0),
        "z": _as_float(entity.get("z"), 0.0),
        "visible_in_wisdom": _as_bool(entity.get("visible_in_wisdom"), True),
        "visible_in_editor": _as_bool(entity.get("visible_in_editor"), True),
    }


def normalize_asset_entity(entity: dict) -> dict:
    """Stable projection of a node asset entity for hashing."""
    entity = entity if isinstance(entity, dict) else {}
    config_json = entity.get("config_json")
    if config_json is None:
        config_json = "{}"
    elif not isinstance(config_json, str):
        try:
            config_json = json.dumps(config_json, ensure_ascii=False, sort_keys=True)
        except Exception:
            config_json = "{}"
    return {
        "node_uid": str(entity.get("node_uid") or ""),
        "scope": str(entity.get("scope") or "user"),
        "title": str(entity.get("title") or ""),
        "visibility": str(entity.get("visibility") or "private"),
        "version": _as_int(entity.get("version"), 1) or 1,
        "content_hash": str(entity.get("content_hash") or ""),
        "signature": str(entity.get("signature") or ""),
        "availability": str(entity.get("availability") or "local"),
        "published": _as_bool(entity.get("published"), False),
        "node_type": str(entity.get("node_type") or ""),
        "config_json": config_json,
        "locked": _as_bool(entity.get("locked"), False),
        "editable": _as_bool(entity.get("editable"), True),
        "derived_from": str(entity.get("derived_from") or ""),
    }


_NORMALIZERS = {
    "graphs": normalize_graph_entity,
    "scene_objects": normalize_scene_entity,
    "node_assets": normalize_asset_entity,
}


def entity_hash(collection: str, entity: dict) -> str:
    """Deterministic sha256 over the normalized entity (reproducible on both sides)."""
    if collection not in _NORMALIZERS:
        raise ValueError("unknown collection: " + str(collection))
    normalized = _NORMALIZERS[collection](entity)
    return hashlib.sha256(_canonical(normalized)).hexdigest()


def _push_result(collection, entity_id, status, base_hash="", current_hash="",
                 payload_hash="", version=0, message=""):
    return {
        "collection": str(collection or ""),
        "entity_id": str(entity_id or ""),
        "status": status,
        "base_hash": str(base_hash or ""),
        "current_hash": str(current_hash or ""),
        "payload_hash": str(payload_hash or ""),
        "version": _as_int(version, 0),
        "message": str(message or ""),
    }


def _current_graph_entity(row) -> dict:
    try:
        graph = json.loads(row["graph_json"] or "{}")
    except Exception:
        graph = {}
    if not isinstance(graph, dict):
        graph = {}
    return normalize_graph_entity({
        "graph_uid": row["graph_uid"],
        "name": row["name"],
        "description": row["description"],
        "status": row["status"],
        "graph": graph,
    })


def _current_scene_entity(row) -> dict:
    return normalize_scene_entity({
        "graph_uid": row["graph_uid"],
        "node_id": row["node_id"],
        "node_uid": row["node_uid"],
        "layer_id": row["layer_id"],
        "x": row["x"],
        "y": row["y"],
        "z": row["z"],
        "visible_in_wisdom": row["visible_in_wisdom"],
        "visible_in_editor": row["visible_in_editor"],
    })


def _current_asset_entity(row) -> dict:
    return normalize_asset_entity({
        "node_uid": row["node_uid"],
        "scope": row["scope"],
        "title": row["title"],
        "visibility": row["visibility"],
        "version": row["version"],
        "content_hash": row["content_hash"],
        "signature": row["signature"],
        "availability": row["availability"],
        "published": row["published"],
        "node_type": row["node_type"],
        "config_json": row["config_json"],
        "locked": row["locked"],
        "editable": row["editable"],
        "derived_from": row["derived_from"],
    })


def _push_graph(cur, target: str, item: dict, base_hash: str, now: str) -> dict:
    from . import node_graph_service

    payload = normalize_graph_entity(item)
    uid = payload["graph_uid"].strip()
    payload_hash = entity_hash("graphs", payload)
    if not uid:
        return _push_result("graphs", "", "skipped", base_hash, "", payload_hash, 0,
                            "graph_uid required")
    existing = cur.execute(
        "SELECT id,graph_uid,owner_sases_id,name,description,status,graph_json,version "
        "FROM node_graphs WHERE graph_uid=?", (uid,)
    ).fetchone()
    if existing is not None and str(existing["owner_sases_id"] or "") != target:
        return _push_result("graphs", uid, "conflict", base_hash, "", payload_hash, 0,
                            "graph belongs to another owner")
    current_hash = ""
    current_version = 0
    if existing is not None:
        current_hash = entity_hash("graphs", _current_graph_entity(existing))
        current_version = _as_int(existing["version"], 1) or 1
    if current_hash and current_hash == payload_hash:
        return _push_result("graphs", uid, "unchanged", base_hash, current_hash,
                            payload_hash, current_version, "")
    if current_hash != base_hash:
        return _push_result("graphs", uid, "conflict", base_hash, current_hash,
                            payload_hash, current_version,
                            "base_hash does not match current HZ entity")
    clean = node_graph_service.validate_graph(target, payload["graph"], graph_uid=uid, allow_empty=True)
    graph_json = json.dumps(clean, ensure_ascii=False)
    if existing is None:
        version = 1
        cur.execute(
            "INSERT INTO node_graphs(graph_uid,owner_sases_id,name,description,status,"
            "graph_json,version,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (uid, target, payload["name"], payload["description"], payload["status"],
             graph_json, version, now, now),
        )
    else:
        version = current_version + 1
        cur.execute(
            "UPDATE node_graphs SET name=?,description=?,status=?,graph_json=?,version=?,"
            "updated_at=? WHERE id=?",
            (payload["name"], payload["description"], payload["status"], graph_json,
             version, now, int(existing["id"])),
        )
    node_graph_service._snapshot(
        cur, target, uid, version, payload["name"], payload["description"],
        payload["status"], graph_json, source="phone_sync", label="",
    )
    applied_hash = entity_hash("graphs", normalize_graph_entity({
        "graph_uid": uid,
        "name": payload["name"],
        "description": payload["description"],
        "status": payload["status"],
        "graph": clean,
    }))
    return _push_result("graphs", uid, "applied", base_hash, applied_hash, payload_hash,
                        version, "")


def _push_scene(cur, target: str, item: dict, base_hash: str, now: str) -> dict:
    payload = normalize_scene_entity(item)
    graph_uid = payload["graph_uid"].strip()
    node_id = payload["node_id"].strip()
    entity_id = f"{graph_uid}:{node_id}"
    payload_hash = entity_hash("scene_objects", payload)
    if not graph_uid or not node_id:
        return _push_result("scene_objects", entity_id, "skipped", base_hash, "",
                            payload_hash, 0, "graph_uid and node_id required")
    graph_row = cur.execute(
        "SELECT owner_sases_id FROM node_graphs WHERE graph_uid=?", (graph_uid,)
    ).fetchone()
    if graph_row is None:
        return _push_result("scene_objects", entity_id, "skipped", base_hash, "",
                            payload_hash, 0, "graph not found on HZ")
    if str(graph_row["owner_sases_id"] or "") != target:
        return _push_result("scene_objects", entity_id, "conflict", base_hash, "",
                            payload_hash, 0, "graph belongs to another owner")
    existing = cur.execute(
        "SELECT id,graph_uid,node_id,node_uid,layer_id,x,y,z,visible_in_wisdom,"
        "visible_in_editor FROM scene_objects WHERE owner_sases_id=? AND graph_uid=? "
        "AND node_id=?", (target, graph_uid, node_id)
    ).fetchone()
    current_hash = ""
    if existing is not None:
        current_hash = entity_hash("scene_objects", _current_scene_entity(existing))
    if current_hash and current_hash == payload_hash:
        return _push_result("scene_objects", entity_id, "unchanged", base_hash,
                            current_hash, payload_hash, 0, "")
    if current_hash != base_hash:
        return _push_result("scene_objects", entity_id, "conflict", base_hash,
                            current_hash, payload_hash, 0,
                            "base_hash does not match current HZ entity")
    if existing is None:
        cur.execute(
            "INSERT INTO scene_objects(owner_sases_id,graph_uid,node_id,node_uid,layer_id,"
            "x,y,z,visible_in_wisdom,visible_in_editor,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (target, graph_uid, node_id, payload["node_uid"], payload["layer_id"],
             payload["x"], payload["y"], payload["z"],
             1 if payload["visible_in_wisdom"] else 0,
             1 if payload["visible_in_editor"] else 0, now, now),
        )
    else:
        cur.execute(
            "UPDATE scene_objects SET node_uid=?,layer_id=?,x=?,y=?,z=?,"
            "visible_in_wisdom=?,visible_in_editor=?,updated_at=? WHERE id=?",
            (payload["node_uid"], payload["layer_id"], payload["x"], payload["y"],
             payload["z"], 1 if payload["visible_in_wisdom"] else 0,
             1 if payload["visible_in_editor"] else 0, now, int(existing["id"])),
        )
    return _push_result("scene_objects", entity_id, "applied", base_hash, payload_hash,
                        payload_hash, 0, "")


def _push_asset(cur, target: str, item: dict, base_hash: str, now: str) -> dict:
    from . import sync_service

    payload = normalize_asset_entity(item)
    uid = payload["node_uid"].strip()
    payload_hash = entity_hash("node_assets", payload)
    if not uid:
        return _push_result("node_assets", "", "skipped", base_hash, "", payload_hash,
                            0, "node_uid required")
    existing = cur.execute(
        "SELECT node_uid,owner_sases_id,scope,title,visibility,version,content_hash,"
        "signature,availability,published,node_type,config_json,locked,editable,"
        "derived_from FROM node_assets WHERE node_uid=?", (uid,)
    ).fetchone()
    current_hash = ""
    if existing is not None:
        owner = str(existing["owner_sases_id"] or "")
        if not owner or owner != target:
            return _push_result("node_assets", uid, "skipped", base_hash, "", payload_hash,
                                0, "asset owner is not this user")
        if str(existing["scope"] or "") == "official":
            return _push_result("node_assets", uid, "skipped", base_hash, "", payload_hash,
                                0, "official asset cannot be overwritten")
        if _as_bool(existing["published"], False):
            return _push_result("node_assets", uid, "skipped", base_hash, "", payload_hash,
                                0, "published asset cannot be overwritten")
        if _as_bool(existing["locked"], False):
            return _push_result("node_assets", uid, "skipped", base_hash, "", payload_hash,
                                0, "locked asset cannot be overwritten")
        current_hash = entity_hash("node_assets", _current_asset_entity(existing))
    if payload["scope"] == "official":
        return _push_result("node_assets", uid, "skipped", base_hash, current_hash,
                            payload_hash, 0, "official scope is not allowed from phone")
    if payload["published"]:
        return _push_result("node_assets", uid, "skipped", base_hash, current_hash,
                            payload_hash, 0, "published asset is not allowed from phone")
    if payload["locked"]:
        return _push_result("node_assets", uid, "skipped", base_hash, current_hash,
                            payload_hash, 0, "locked asset is not allowed from phone")
    try:
        config = json.loads(payload["config_json"] or "{}")
    except Exception:
        return _push_result("node_assets", uid, "skipped", base_hash, current_hash,
                            payload_hash, 0, "config_json is not valid JSON")
    secret = sync_service._has_secret(config)
    if secret:
        return _push_result("node_assets", uid, "skipped", base_hash, current_hash,
                            payload_hash, 0, "config_json contains secret field: " + str(secret))
    if current_hash and current_hash == payload_hash:
        return _push_result("node_assets", uid, "unchanged", base_hash, current_hash,
                            payload_hash, payload["version"], "")
    if current_hash != base_hash:
        return _push_result("node_assets", uid, "conflict", base_hash, current_hash,
                            payload_hash, payload["version"],
                            "base_hash does not match current HZ entity")
    cur.execute(
        "INSERT OR REPLACE INTO node_assets(node_uid,owner_sases_id,scope,title,visibility,"
        "version,content_hash,signature,availability,published,node_type,config_json,locked,"
        "editable,derived_from,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (uid, target, payload["scope"], payload["title"], payload["visibility"],
         payload["version"], payload["content_hash"], payload["signature"],
         payload["availability"], 1 if payload["published"] else 0, payload["node_type"],
         payload["config_json"], 1 if payload["locked"] else 0,
         1 if payload["editable"] else 0, payload["derived_from"], now),
    )
    return _push_result("node_assets", uid, "applied", base_hash, payload_hash,
                        payload_hash, payload["version"], "")


_PUSHERS = {
    "graphs": _push_graph,
    "scene_objects": _push_scene,
    "node_assets": _push_asset,
}


def push_entities(user_sases_id: str, device_id: str, entities) -> dict:
    """Apply phone-pushed entities for one user with hash-based conflict detection.

    The target owner is always ``user_sases_id``; any owner field in the payload
    is ignored. Nothing is ever deleted here.
    """
    from core.db import db_cursor
    from . import node_asset_store, node_graph_service, scene_object_service

    target = str(user_sases_id or "").strip()
    if not target:
        raise ValueError("user_sases_id required")
    device = str(device_id or "").strip()
    if not device:
        raise ValueError("device_id required")
    if not isinstance(entities, list):
        raise ValueError("entities must be a list")
    if len(entities) > MAX_PUSH_ENTITIES:
        raise ValueError("too many entities (max %d)" % MAX_PUSH_ENTITIES)
    node_graph_service.ensure_schema()
    node_asset_store.ensure_schema()
    scene_object_service.ensure_schema()
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    results = []
    with db_cursor(commit=True) as cur:
        for item in entities:
            if not isinstance(item, dict):
                results.append(_push_result("", "", "skipped", message="entity must be an object"))
                continue
            collection = str(item.get("collection") or "").strip()
            entity = item.get("entity")
            if not isinstance(entity, dict):
                entity = item.get("payload") if isinstance(item.get("payload"), dict) else {}
            base_hash = str(item.get("base_hash") or "").strip()
            pusher = _PUSHERS.get(collection)
            if pusher is None:
                results.append(_push_result(collection, item.get("entity_id") or "", "skipped",
                                            base_hash, "", "", 0,
                                            "unknown collection: " + collection))
                continue
            try:
                results.append(pusher(cur, target, entity, base_hash, now))
            except Exception as exc:  # one bad entity must not break the batch
                results.append(_push_result(collection, item.get("entity_id") or "", "skipped",
                                            base_hash, "", "", 0,
                                            "error: " + str(exc)[:200]))
    return {"ok": True, "device_id": device, "results": results}
