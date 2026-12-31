from core.harness_models import ModuleManifest
from core.harness_runtime import LEGACY_CORE_TOOL_IDS, harness_runtime
from core.services.tool_selector import select_mcp_entries


def test_new_manifest_defaults_to_extension():
    manifest = ModuleManifest(id="new.agi.tool", name="new tool")
    assert manifest.tier == "extension"


def test_legacy_core_remains_core():
    assert "file_read" in LEGACY_CORE_TOOL_IDS
    assert "search_tools" in LEGACY_CORE_TOOL_IDS
    assert harness_runtime.get_tool("file_read").tier == "core"
    assert harness_runtime.get_tool("search_tools").tier == "core"


def test_extension_is_still_extension():
    assert harness_runtime.get_tool("answer").tier == "extension"


def test_mcp_entries_are_bounded_by_relevance():
    entries = [
        {"name": "mcp.1.calculator", "description": "calculate arithmetic"},
        {"name": "mcp.1.calendar", "description": "read calendar events"},
        {"name": "mcp.1.mail", "description": "read mail"},
    ]
    selected = select_mcp_entries("calculate 123*456", entries, limit=1)
    assert len(selected) == 1
    assert selected[0]["name"] == "mcp.1.calculator"
    assert len(select_mcp_entries("", entries, limit=2)) == 2


def test_auxiliary_tool_catalogs_include_extensions():
    from core.services import capsule_service
    from core.tool_install_service import catalog

    installed = catalog()
    assert any(item["id"] == "answer" for item in installed["tools"])

    capsules = capsule_service.list_capsules(900028)
    extension = next(group for group in capsules["groups"] if group["id"] == "extension")
    assert extension["default_on"] is False
    assert any(item["id"] == "answer" for item in extension["items"])


def test_supervisor_decider_uses_full_tool_pool():
    import inspect
    from core.services.supervisor import decider

    assert "list_all_tools" in inspect.getsource(decider.decide_next_step)
