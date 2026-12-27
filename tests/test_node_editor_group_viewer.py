from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NODE_EDITOR = (ROOT / "static" / "node_editor.html").read_text(encoding="utf-8")


def test_group_viewer_has_open_and_convert_controls():
    assert 'id="groupViewerOpen"' in NODE_EDITOR
    assert 'id="groupViewerConvert"' in NODE_EDITOR
    assert "delete _cfg.graph" in NODE_EDITOR
    assert "graph_uid" in NODE_EDITOR
    assert 'id="groupViewerMap"' in NODE_EDITOR
    assert 'id="groupOutputEditor"' in NODE_EDITOR
    assert "output_map" in NODE_EDITOR
