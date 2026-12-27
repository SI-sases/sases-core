"""User-authenticated Wisdom entity push: hashes, conflicts and asset guards."""
import pytest

import core.db as db
from core.services import (
    node_asset_store,
    node_catalog_service,
    node_graph_service,
    scene_object_service,
    wisdom_snapshot_service as wss,
)


def _official(_uid):
    return {"scope": "official", "owner_sases_id": "", "title": "test"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "wisdom_push.db"))
    monkeypatch.setattr(db, "_INIT_DONE", False)
    db.init_db()
    monkeypatch.setattr(node_catalog_service, "get_node", _official)
    node_graph_service.ensure_schema()
    scene_object_service.ensure_schema()
    node_asset_store.ensure_schema()
    return wss


def _graph(name="g"):
    graph = {
        "nodes": [{"id": "n1", "node_type": "si.media.audio.load", "x": 0, "y": 0}],
        "edges": [],
        "layers": [{"id": "L1", "name": "Layer", "visible": True, "locked": False, "color": "#ffffff"}],
        "timeline": {"fps": 24, "duration": 4, "loop": False, "tracks": []},
    }
    return {"graph_uid": "uid-1", "name": name, "description": "", "status": "draft",
            "graph": graph}


def _push(env, entities, owner="owner1", device="phone-1"):
    return env.push_entities(owner, device, entities)["results"]


def _graph_push(env, graph, base=""):
    return _push(env, [{"collection": "graphs", "entity_id": graph["graph_uid"],
                        "base_hash": base, "payload": graph}])[0]


def test_graph_create_update_unchanged_and_conflict(env):
    graph = _graph()
    clean_graph = node_graph_service.validate_graph("owner1", graph["graph"], "uid-1", allow_empty=True)
    graph["graph"] = clean_graph

    first = _graph_push(env, graph)
    assert first["status"] == "applied"
    assert first["version"] == 1
    assert first["current_hash"] == env.entity_hash("graphs", graph)

    stored = node_graph_service.get_graph("owner1", "uid-1")
    assert stored["version"] == 1
    assert stored["graph"]["schema_version"] == 3
    assert stored["graph"]["layers"][0]["id"] == "L1"
    assert stored["graph"]["timeline"]["fps"] == 24

    unchanged = _graph_push(env, graph, first["current_hash"])
    assert unchanged["status"] == "unchanged"

    graph2 = _graph("g2")
    graph2["graph"] = node_graph_service.validate_graph("owner1", graph2["graph"], "uid-1", allow_empty=True)
    second = _graph_push(env, graph2, first["current_hash"])
    assert second["status"] == "applied"
    assert second["version"] == 2
    assert second["current_hash"] == env.entity_hash("graphs", graph2)

    stale = _graph_push(env, graph, first["current_hash"])
    assert stale["status"] == "conflict"
    current = node_graph_service.get_graph("owner1", "uid-1")
    assert current["name"] == "g2"
    assert current["version"] == 2


def test_graph_owner_isolation(env):
    other = node_graph_service.create_graph(
        "owner2", "other",
        graph={"nodes": [{"id": "n1", "node_type": "si.media.audio.load", "x": 0, "y": 0}], "edges": []},
    )
    graph = _graph("mine")
    graph["graph_uid"] = other["graph_uid"]
    graph["graph"] = node_graph_service.validate_graph("owner1", graph["graph"], graph["graph_uid"], allow_empty=True)
    result = _graph_push(env, graph)
    assert result["status"] == "conflict"
    owner = node_graph_service.get_graph("owner2", other["graph_uid"])
    assert owner is not None and owner["name"] == "other"


def test_scene_apply_unchanged_conflict(env):
    graph = _graph()
    graph["graph"] = node_graph_service.validate_graph("owner1", graph["graph"], "uid-1", allow_empty=True)
    _graph_push(env, graph)
    scene = {"graph_uid": "uid-1", "node_id": "n1", "node_uid": "u1", "layer_id": "L1",
             "x": 1.5, "y": 2.5, "z": 0, "visible_in_wisdom": True, "visible_in_editor": True}
    first = _push(env, [{"collection": "scene_objects", "entity_id": "uid-1:n1",
                         "base_hash": "", "payload": scene}])[0]
    assert first["status"] == "applied"
    assert first["current_hash"] == env.entity_hash("scene_objects", scene)
    assert scene_object_service.list_objects("owner1", include_unpublished=True)[0]["x"] == 1.5

    scene2 = dict(scene, x=9.0)
    second = _push(env, [{"collection": "scene_objects", "entity_id": "uid-1:n1",
                          "base_hash": first["current_hash"], "payload": scene2}])[0]
    assert second["status"] == "applied"
    assert second["current_hash"] == env.entity_hash("scene_objects", scene2)

    conflict = _push(env, [{"collection": "scene_objects", "entity_id": "uid-1:n1",
                            "base_hash": first["current_hash"], "payload": scene}])[0]
    assert conflict["status"] == "conflict"
    assert scene_object_service.list_objects("owner1", include_unpublished=True)[0]["x"] == 9.0


def _asset(**kw):
    asset = {"node_uid": "asset-1", "scope": "user", "title": "My node", "visibility": "private",
             "version": 1, "content_hash": "h1", "signature": "", "availability": "local",
             "published": False, "node_type": "text.input", "config_json": "{}",
             "locked": False, "editable": True, "derived_from": ""}
    asset.update(kw)
    return asset


def test_asset_private_apply_and_guards(env):
    asset = _asset()
    first = _push(env, [{"collection": "node_assets", "entity_id": "asset-1",
                         "base_hash": "", "payload": asset}])[0]
    assert first["status"] == "applied"
    assert first["current_hash"] == env.entity_hash("node_assets", asset)

    secret = _asset(config_json='{"api_key":"not-allowed"}')
    blocked = _push(env, [{"collection": "node_assets", "entity_id": "asset-1",
                           "base_hash": first["current_hash"], "payload": secret}])[0]
    assert blocked["status"] == "skipped"
    assert "secret" in blocked["message"]

    published = _asset(published=True)
    blocked2 = _push(env, [{"collection": "node_assets", "entity_id": "asset-1",
                            "base_hash": first["current_hash"], "payload": published}])[0]
    assert blocked2["status"] == "skipped"


def test_official_asset_not_overwritten(env):
    official = _asset(node_uid="asset-official", scope="official")
    with db.db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO node_assets(node_uid,owner_sases_id,scope,title,visibility,version,"
            "content_hash,signature,availability,published,node_type,config_json,locked,"
            "editable,derived_from,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("asset-official", "", "official", "Official", "published", 1, "h", "", "local",
             0, "", "{}", 1, 0, "", "2026-12-26T00:00:00"),
        )
    push = _asset(node_uid="asset-official", scope="user", title="hijack")
    result = _push(env, [{"collection": "node_assets", "entity_id": "asset-official",
                          "base_hash": "", "payload": push}])[0]
    assert result["status"] == "skipped"
    with db.db_cursor() as cur:
        row = cur.execute("SELECT scope,title FROM node_assets WHERE node_uid='asset-official'").fetchone()
    assert (row["scope"], row["title"]) == ("official", "Official")
