from core.services.agent_loop import _tool_schemas


def test_adapter_list_is_sub_discoverable_only():
    sub = {x["function"]["name"] for x in _tool_schemas(profile="sub")}
    main = {x["function"]["name"] for x in _tool_schemas(profile="main")}
    assert "adapter_list" in sub
    assert "adapter_list" not in main


def test_adapter_list_route_is_read_only_bridge():
    from core.tool_gateway import _route

    result = _route("adapter_list", {})
    assert result.success
    assert isinstance(result.result, dict)
    assert "adapters" in result.result
