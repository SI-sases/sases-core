"""Tests for node editor graph-level layers (A1)."""
import pytest

from core.services import node_graph_service


def _official(_uid):
    return {"scope": "official", "owner_sases_id": "", "title": "test"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    import core.db as db
    from core.services import node_catalog_service
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "graph.db"))
    monkeypatch.setattr(db, "_INIT_DONE", False)
    db.init_db()
    monkeypatch.setattr(node_catalog_service, "get_node", _official)
    return node_graph_service


def _node(nid="n1", layer_id=None):
    n = {"id": nid, "node_type": "si.media.audio.load", "x": 0, "y": 0}
    if layer_id is not None:
        n["layer_id"] = layer_id
    return n


def _layer(lid="L1", **kw):
    d = {"id": lid, "name": "Layer " + lid, "visible": True, "locked": False, "color": "#ffffff"}
    d.update(kw)
    return d


# ---- validate_graph -------------------------------------------------------

def test_validate_legacy_graph_schema_2(env):
    out = env.validate_graph("owner1", {"nodes": [_node()], "edges": []})
    assert out["schema_version"] == 2
    assert "layers" not in out
    assert "layer_id" not in out["nodes"][0]


def test_validate_keeps_layers_and_node_layer_id(env):
    graph = {"nodes": [_node("n1", "L1"), _node("n2")], "edges": [], "layers": [_layer("L1")]}
    out = env.validate_graph("owner1", graph)
    assert out["schema_version"] == 3
    assert out["layers"] == [_layer("L1")]
    assert out["nodes"][0]["layer_id"] == "L1"
    assert "layer_id" not in out["nodes"][1]


def test_validate_explicit_empty_layers_is_schema_3(env):
    out = env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "layers": []})
    assert out["schema_version"] == 3
    assert out["layers"] == []


def test_validate_node_layer_without_layers_field_rejected(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node("n1", "L1")], "edges": []})


def test_validate_unknown_layer_id_rejected(env):
    graph = {"nodes": [_node("n1", "L9")], "edges": [], "layers": [_layer("L1")]}
    with pytest.raises(ValueError):
        env.validate_graph("owner1", graph)


def test_validate_invalid_layers_rejected(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "layers": "nope"})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "layers": [{"id": ""}]})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "layers": [_layer("L1"), _layer("L1")]})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "layers": [_layer("L1", visible="yes")]})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "layers": [_layer("L1", name="x" * 200)]})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "layers": [_layer("L1", color="c" * 100)]})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "layers": [_layer("L%d" % i) for i in range(101)]})


def test_validate_empty_nodes_requires_allow_empty(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [], "edges": []})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [], "edges": [], "layers": [_layer("L1")]})
    out = env.validate_graph("owner1", {"nodes": [], "edges": [], "layers": [_layer("L1")]}, allow_empty=True)
    assert out["schema_version"] == 3
    assert out["layers"] == [_layer("L1")]
    assert out["nodes"] == []
    out2 = env.validate_graph("owner1", {"nodes": [], "edges": []}, allow_empty=True)
    assert out2["schema_version"] == 2


# ---- persistence roundtrip ------------------------------------------------

def test_create_update_patch_roundtrip(env):
    created = env.create_graph("owner1", "g", "", {
        "nodes": [_node("n1", "L1")], "edges": [], "layers": [_layer("L1"), _layer("L2")],
    })
    uid = created["graph_uid"]
    g = created["graph"]
    assert g["schema_version"] == 3
    assert [l["id"] for l in g["layers"]] == ["L1", "L2"]
    assert g["nodes"][0]["layer_id"] == "L1"

    # update keeps layers and node layer_id
    updated = env.update_graph("owner1", uid, {"graph": {
        "nodes": [_node("n1", "L2")], "edges": [], "layers": [_layer("L1"), _layer("L2")],
    }})
    assert updated["graph"]["nodes"][0]["layer_id"] == "L2"
    assert len(updated["graph"]["layers"]) == 2

    # legacy client omits layers -> existing layers preserved
    legacy = env.update_graph("owner1", uid, {"graph": {"nodes": [_node("n1", "L2")], "edges": []}})
    assert [l["id"] for l in legacy["graph"]["layers"]] == ["L1", "L2"]
    assert legacy["graph"]["schema_version"] == 3

    # patch add_node with layer_id, update_node set/clear layer_id
    v = legacy["version"]
    patched = env.apply_patch("owner1", uid, v, [
        {"op": "add_node", "id": "n2", "node_type": "si.media.audio.load", "x": 1, "y": 2, "layer_id": "L1"},
    ])
    by_id = {n["id"]: n for n in patched["graph"]["nodes"]}
    assert by_id["n2"]["layer_id"] == "L1"
    assert [l["id"] for l in patched["graph"]["layers"]] == ["L1", "L2"]

    v = patched["version"]
    patched = env.apply_patch("owner1", uid, v, [
        {"op": "update_node", "id": "n2", "layer_id": "L2"},
    ])
    by_id = {n["id"]: n for n in patched["graph"]["nodes"]}
    assert by_id["n2"]["layer_id"] == "L2"

    v = patched["version"]
    patched = env.apply_patch("owner1", uid, v, [
        {"op": "update_node", "id": "n2", "layer_id": ""},
    ])
    by_id = {n["id"]: n for n in patched["graph"]["nodes"]}
    assert "layer_id" not in by_id["n2"]
    assert [l["id"] for l in patched["graph"]["layers"]] == ["L1", "L2"]

    # new client clears layers with explicit []
    v = patched["version"]
    cleared = env.update_graph("owner1", uid, {"graph": {
        "nodes": [_node("n1")], "edges": [], "layers": [],
    }})
    assert cleared["graph"]["layers"] == []
    assert cleared["graph"]["schema_version"] == 3


def test_create_empty_graph_with_layers(env):
    created = env.create_graph("owner1", "empty", "", {"nodes": [], "edges": [], "layers": [_layer("L1")]})
    g = created["graph"]
    assert g["schema_version"] == 3
    assert g["nodes"] == []
    assert g["layers"] == [_layer("L1")]
    fetched = env.get_graph("owner1", created["graph_uid"])
    assert fetched["graph"]["layers"] == [_layer("L1")]


def test_create_legacy_empty_graph_schema_2(env):
    created = env.create_graph("owner1", "legacy", "", {"nodes": [], "edges": []})
    assert created["graph"]["schema_version"] == 2
    assert "layers" not in created["graph"]


def test_patch_rejects_unknown_layer_id(env):
    created = env.create_graph("owner1", "g", "", {
        "nodes": [_node("n1", "L1")], "edges": [], "layers": [_layer("L1")],
    })
    uid = created["graph_uid"]
    with pytest.raises(ValueError):
        env.apply_patch("owner1", uid, created["version"], [
            {"op": "add_node", "id": "n2", "node_type": "si.media.audio.load", "layer_id": "NOPE"},
        ])


def test_restore_version_keeps_layers(env):
    created = env.create_graph("owner1", "g", "", {
        "nodes": [_node("n1", "L1")], "edges": [], "layers": [_layer("L1")],
    })
    uid = created["graph_uid"]
    env.update_graph("owner1", uid, {"graph": {"nodes": [_node("n1")], "edges": [], "layers": []}})
    restored = env.restore_version("owner1", uid, 1)
    assert restored["graph"]["layers"] == [_layer("L1")]
    assert restored["graph"]["nodes"][0]["layer_id"] == "L1"
    assert restored["graph"]["schema_version"] == 3


# ---- timeline validation --------------------------------------------------

def _track(tid="t1", node_id="n1", prop="opacity", keyframes=None):
    return {"id": tid, "node_id": node_id, "property": prop,
            "keyframes": keyframes if keyframes is not None else [{"time": 0, "value": 0}]}


def _timeline(tracks=None, **kw):
    d = {"fps": 30, "duration": 10, "loop": False, "tracks": tracks if tracks is not None else [_track()]}
    d.update(kw)
    return d


def test_validate_timeline_schema_3(env):
    out = env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "timeline": _timeline()})
    assert out["schema_version"] == 3
    assert out["timeline"]["fps"] == 30.0
    assert out["timeline"]["duration"] == 10.0
    assert out["timeline"]["loop"] is False
    assert out["timeline"]["tracks"][0]["node_id"] == "n1"
    assert out["timeline"]["tracks"][0]["keyframes"][0]["easing"] == "linear"


def test_validate_timeline_defaults_and_keyframe_sort(env):
    out = env.validate_graph("owner1", {
        "nodes": [_node()], "edges": [],
        "timeline": {"tracks": [_track(keyframes=[{"time": 2, "value": "b"}, {"time": 0.5, "value": "a"}])]},
    })
    assert out["timeline"]["fps"] == 30.0
    assert out["timeline"]["duration"] == 10.0
    assert out["timeline"]["loop"] is False
    assert [k["time"] for k in out["timeline"]["tracks"][0]["keyframes"]] == [0.5, 2.0]


def test_validate_timeline_invalid_fps_and_duration(env):
    for bad in (0, -1, 241, "30", True):
        with pytest.raises(ValueError):
            env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "timeline": _timeline(fps=bad)})
    for bad in (0, -5, 3601, "10", True):
        with pytest.raises(ValueError):
            env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "timeline": _timeline(duration=bad)})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "timeline": _timeline(loop="yes")})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "timeline": "nope"})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [], "timeline": _timeline(tracks="nope")})


def test_validate_timeline_unknown_node_rejected(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(node_id="ghost")])})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(node_id="")])})


def test_validate_timeline_property_empty_rejected(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(prop="")])})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(prop="p" * 65)])})


def test_validate_timeline_keyframe_out_of_range(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(keyframes=[{"time": -0.1, "value": 1}])])})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(keyframes=[{"time": 10.5, "value": 1}])])})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(keyframes=[{"time": "1", "value": 1}])])})


def test_validate_timeline_duplicate_track_id_rejected(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track("t1"), _track("t1")])})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track("")])})


def test_validate_timeline_limits(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track("t%d" % i) for i in range(201)])})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(keyframes=[{"time": 0, "value": i} for i in range(2001)])])})
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [_node()], "edges": [],
                                      "timeline": _timeline(tracks=[_track(keyframes=[{"time": 0, "value": 1, "easing": "e" * 40}])])})


def test_validate_timeline_tracks_require_nodes(env):
    with pytest.raises(ValueError):
        env.validate_graph("owner1", {"nodes": [], "edges": [], "timeline": _timeline()}, allow_empty=True)
    out = env.validate_graph("owner1", {"nodes": [], "edges": [], "timeline": _timeline(tracks=[])}, allow_empty=True)
    assert out["schema_version"] == 3
    assert out["timeline"]["tracks"] == []


# ---- timeline persistence -------------------------------------------------

def test_timeline_create_update_patch_roundtrip(env):
    created = env.create_graph("owner1", "g", "", {
        "nodes": [_node("n1"), _node("n2")], "edges": [], "timeline": _timeline(),
    })
    uid = created["graph_uid"]
    assert created["graph"]["schema_version"] == 3
    assert created["graph"]["timeline"]["tracks"][0]["id"] == "t1"
    assert env.get_graph("owner1", uid)["graph"]["timeline"]["tracks"][0]["node_id"] == "n1"

    updated = env.update_graph("owner1", uid, {"graph": {
        "nodes": [_node("n1"), _node("n2")], "edges": [],
        "timeline": _timeline(tracks=[_track("t1", "n1"), _track("t2", "n2", "scale")]),
    }})
    assert [t["id"] for t in updated["graph"]["timeline"]["tracks"]] == ["t1", "t2"]

    v = updated["version"]
    patched = env.apply_patch("owner1", uid, v, [
        {"op": "add_node", "id": "n3", "node_type": "si.media.audio.load", "x": 1, "y": 2},
    ])
    assert [t["id"] for t in patched["graph"]["timeline"]["tracks"]] == ["t1", "t2"]

    v = patched["version"]
    patched = env.apply_patch("owner1", uid, v, [{"op": "remove", "id": "n2"}])
    assert [t["id"] for t in patched["graph"]["timeline"]["tracks"]] == ["t1"]
    assert [n["id"] for n in patched["graph"]["nodes"]] == ["n1", "n3"]

    # version restore keeps the timeline snapshot
    restored = env.restore_version("owner1", uid, 1)
    assert restored["graph"]["timeline"]["tracks"][0]["id"] == "t1"
    assert restored["graph"]["schema_version"] == 3


def test_timeline_patch_remove_last_node_keeps_empty_tracks(env):
    created = env.create_graph("owner1", "g", "", {
        "nodes": [_node("n1")], "edges": [], "timeline": _timeline(),
    })
    uid = created["graph_uid"]
    patched = env.apply_patch("owner1", uid, created["version"], [{"op": "remove", "id": "n1"}])
    g = patched["graph"]
    assert g["nodes"] == []
    assert g["schema_version"] == 3
    assert g["timeline"]["tracks"] == []
    assert env.get_graph("owner1", uid)["graph"]["timeline"]["tracks"] == []


def test_timeline_legacy_update_keeps_and_prunes(env):
    created = env.create_graph("owner1", "g", "", {
        "nodes": [_node("n1"), _node("n2")], "edges": [],
        "timeline": _timeline(tracks=[_track("t1", "n1"), _track("t2", "n2")]),
    })
    uid = created["graph_uid"]

    # legacy client omits timeline -> stored timeline preserved
    legacy = env.update_graph("owner1", uid, {"graph": {"nodes": [_node("n1"), _node("n2")], "edges": []}})
    assert [t["id"] for t in legacy["graph"]["timeline"]["tracks"]] == ["t1", "t2"]

    # legacy client deletes n2 without sending timeline -> its track is dropped
    legacy = env.update_graph("owner1", uid, {"graph": {"nodes": [_node("n1")], "edges": []}})
    assert [t["id"] for t in legacy["graph"]["timeline"]["tracks"]] == ["t1"]

    # legacy client deletes the last node -> empty tracks still save
    legacy = env.update_graph("owner1", uid, {"graph": {"nodes": [], "edges": []}})
    assert legacy["graph"]["nodes"] == []
    assert legacy["graph"]["timeline"]["tracks"] == []
    assert legacy["graph"]["schema_version"] == 3

    # explicit timeline: null clears it
    cleared = env.update_graph("owner1", uid, {"graph": {"nodes": [_node("n1")], "edges": [], "timeline": None}})
    assert "timeline" not in cleared["graph"]
    assert cleared["graph"]["schema_version"] == 2


def test_timeline_schema_2_graph_has_no_timeline(env):
    created = env.create_graph("owner1", "legacy", "", {"nodes": [_node()], "edges": []})
    assert created["graph"]["schema_version"] == 2
    assert "timeline" not in created["graph"]
    uid = created["graph_uid"]
    updated = env.update_graph("owner1", uid, {"graph": {"nodes": [_node()], "edges": []}})
    assert "timeline" not in updated["graph"]
    assert updated["graph"]["schema_version"] == 2


def test_timeline_only_empty_graph_saves(env):
    created = env.create_graph("owner1", "empty", "", {
        "nodes": [], "edges": [], "timeline": _timeline(tracks=[]),
    })
    g = created["graph"]
    assert g["schema_version"] == 3
    assert g["nodes"] == []
    assert g["timeline"]["tracks"] == []
    fetched = env.get_graph("owner1", created["graph_uid"])
    assert fetched["graph"]["timeline"]["tracks"] == []
