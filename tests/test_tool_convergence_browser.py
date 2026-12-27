from core.services.agent_loop import _tool_schemas


def _names(profile="main"):
    return {x["function"]["name"] for x in _tool_schemas(profile=profile)}


def test_legacy_browser_tools_are_hidden_from_model_schema():
    for profile in ("main", "sub"):
        names = _names(profile)
        for legacy in ("browser_fill", "browser_wait_for", "browser_extract",
                       "browser_click_element", "browser_visual_click", "browser_click_at",
                       "browser_click_target", "browser_fill_targets", "browser_click"):
            assert legacy not in names


def test_canonical_browser_tools_remain_available():
    names = _names("main")
    for canonical in ("browser_open", "browser_snapshot", "browser_act"):
        assert canonical in names
