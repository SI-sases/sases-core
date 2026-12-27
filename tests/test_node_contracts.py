import pytest

from core.services.node_graph_service import validate_graph


def _graph(nodes, edges):
    return {"nodes": nodes, "edges": edges}


def _node(nid, ntype):
    return {"id": nid, "node_type": ntype, "x": 0, "y": 0, "z": 0}


def test_output_fanout():
    g = _graph(
        [_node("a", "si.media.audio.load"), _node("t1", "si.media.audio.trim"), _node("t2", "si.media.audio.trim")],
        [{"from": "a", "to": "t1"}, {"from": "a", "to": "t2"}],
    )
    clean = validate_graph("", g)
    assert len(clean["edges"]) == 2
    assert all(e["from_slot"] == "audio" for e in clean["edges"])


def test_duplicate_input_rejected():
    g = _graph(
        [_node("a", "si.media.audio.load"), _node("b", "si.media.audio.load"), _node("t", "si.media.audio.trim")],
        [{"from": "a", "to": "t"}, {"from": "b", "to": "t"}],
    )
    with pytest.raises(ValueError, match="input slot already connected"):
        validate_graph("", g)


def test_type_mismatch_rejected():
    g = _graph(
        [_node("a", "si.media.audio.load"), _node("v", "si.media.video.export")],
        [{"from": "a", "to": "v"}],
    )
    with pytest.raises(ValueError, match="port type mismatch"):
        validate_graph("", g)


def test_legacy_slots_migrate():
    g = _graph(
        [_node("a", "si.media.audio.load"), _node("t", "si.media.audio.trim")],
        [{"from": "a", "to": "t", "from_port": "out", "to_port": "in"}],
    )
    clean = validate_graph("", g)
    assert clean["edges"][0]["from_port"] == "audio"
    assert clean["edges"][0]["to_port"] == "audio"


def test_geometry_slots():
    g = _graph(
        [_node("box", "si.3d.box"), _node("out", "si.3d.export")],
        [{"from": "box", "to": "out"}],
    )
    clean = validate_graph("", g)
    assert clean["edges"][0]["from_port"] == "geometry"
    assert clean["edges"][0]["to_port"] == "geometry"


def test_unknown_slot_rejected():
    g = _graph(
        [_node("a", "si.media.audio.load"), _node("t", "si.media.audio.trim")],
        [{"from": "a", "to": "t", "from_port": "bogus"}],
    )
    with pytest.raises(ValueError, match="unknown out slot"):
        validate_graph("", g)


def test_group_named_inputs_preserved():
    g = _graph(
        [
            {"id": "v", "node_type": "si.media.video.load", "x": 0, "y": 0, "z": 0},
            {"id": "a", "node_type": "si.media.audio.load", "x": 0, "y": 100, "z": 0},
            {"id": "g", "node_type": "si.group", "x": 250, "y": 50, "z": 0,
             "config": {"input_map": [{"node": "m", "field": "video"}, {"node": "m", "field": "audio"}]}},
        ],
        [
            {"from": "v", "to": "g", "from_port": "video", "to_port": "video"},
            {"from": "a", "to": "g", "from_port": "audio", "to_port": "audio"},
        ],
    )
    clean = validate_graph("", g)
    assert [e["to_port"] for e in clean["edges"]] == ["video", "audio"]


def test_music_score_gets_valid_default_config():
    g = _graph([_node("s", "si.music.score")], [])
    clean = validate_graph("", g)
    score = clean["nodes"][0]["config"]["score"]
    assert score["tempo"] == 120
    assert score["tracks"] and score["tracks"][0]["notes"] == []


def test_music_score_explicit_config_is_preserved():
    custom = {"tempo": 90, "tracks": [{"instrument": "square", "notes": []}]}
    g = _graph([{"id": "s", "node_type": "si.music.score", "x": 0, "y": 0, "z": 0,
                 "config": {"score": custom}}], [])
    clean = validate_graph("", g)
    assert clean["nodes"][0]["config"]["score"] == custom


def test_group_legacy_any_edges_preserved():
    g = _graph(
        [
            {"id": "v", "node_type": "si.media.video.load", "x": 0, "y": 0, "z": 0},
            {"id": "a", "node_type": "si.media.audio.load", "x": 0, "y": 100, "z": 0},
            {"id": "g", "node_type": "si.group", "x": 250, "y": 50, "z": 0,
             "config": {"input_map": [{"node": "m", "field": "video"}, {"node": "m", "field": "audio"}]}},
        ],
        [
            {"from": "v", "to": "g", "to_port": "any"},
            {"from": "a", "to": "g", "to_port": "any"},
        ],
    )
    clean = validate_graph("", g)
    assert [e["to_port"] for e in clean["edges"]] == ["any", "any"]
