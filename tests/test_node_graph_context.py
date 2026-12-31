import json

from core.services import node_graph_context_service


def _large_graph(count: int = 220) -> dict:
    nodes = []
    for i in range(count):
        nodes.append({
            "id": "n%03d" % i,
            "node_type": "si.character.01" if i % 2 else "si.game.station",
            "name": "节点-%03d" % i,
            "config": {"identity": "角色身份-%s" % i, "theme": "theme-%s" % i},
            "x": i * 10, "y": i * 5, "z": 0,
        })
    edges = [{"from": "n%03d" % i, "to": "n%03d" % (i + 1)} for i in range(count - 1)]
    return {"nodes": nodes, "edges": edges}


def test_small_graph_keeps_full_json():
    graph = {"nodes": [{"id": "a", "node_type": "si.output"}], "edges": []}
    text = node_graph_context_service.build(graph, max_chars=12000)
    assert json.loads(text) == graph
    assert "truncated" not in text


def test_large_graph_context_is_valid_and_bounded():
    graph = _large_graph()
    text = node_graph_context_service.build(graph, text="修改角色身份-215", max_chars=12000)
    data = json.loads(text)
    assert len(text) <= 12000
    assert data["truncated"] is True
    assert data["node_count"] == 220
    assert data["edge_count"] == 219
    assert data["node_index"][0].startswith("n000:")
    assert any(node["id"] == "n215" for node in data["nodes"])
    assert data["node_index"]
