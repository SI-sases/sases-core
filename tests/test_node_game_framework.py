"""Contract tests for the node-editor game framework primitives."""
from core.services import game_character_library, node_spec_service


def test_role_library_has_no_pet_attributes():
    assert len(game_character_library.CHARACTERS) == 14
    for item in game_character_library.CHARACTERS:
        assert item["node_uid"].startswith("si.character.")
        assert item["name"]
        assert item["avatar"]
        for forbidden in ("rarity", "camp", "element", "race", "stats"):
            assert forbidden not in item


def test_game_ports_support_multiple_children():
    root = node_spec_service.ports_for("si.game.root")
    assert [p["name"] for p in root["in"]] == ["theme", "layout", "nav", "audio"]
    layout = node_spec_service.ports_for("si.game.layout")
    children = layout["in"][0]
    assert children["name"] == "children"
    assert children["multiple"] is True


def test_color_and_character_nodes_are_available():
    assert node_spec_service.ports_for("si.color.palette")["out"][0]["type"] == "palette"
    assert node_spec_service.ports_for("si.character.01")["out"][0]["type"] == "character"
    assert node_spec_service.ports_for("si.game.station")["out"][0]["type"] == "station"
