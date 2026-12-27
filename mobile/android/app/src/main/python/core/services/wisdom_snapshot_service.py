"""Signed Wisdom scene snapshot export/import.

This is the local-first sync path for scene projections. It deliberately
keeps the snapshot transport small and explicit: a signed JSON envelope can
be moved by file, LAN, or a later Hive replication layer.
"""
from __future__ import annotations

import json
import hashlib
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
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "graphs": graph_rows,
        "scene_objects": scenes,
        "node_assets": assets,
    }
    node_id, identity = _sign_identity()
    return {
        "snapshot": payload,
        "node_id": node_id,
        "public_key": identity.get_public_key_b64(node_id),
        "signature": identity.sign(node_id, _canonical(payload)),
    }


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
# Entity hash normalization (must stay byte-identical with HZ
# core/services/wisdom_snapshot_service.py so both sides agree on hashes).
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
