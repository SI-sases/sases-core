import asyncio

from core.api_routes import node_graph_routes as routes


def test_intent_alias_uses_main_pipeline_and_keeps_legacy_keys(monkeypatch):
    seen = {}

    async def fake_main(graph_uid, body, user_id):
        seen.update({"graph_uid": graph_uid, "content": body.content,
                     "agent_id": body.agent_id, "user_id": user_id})
        return {"reply": "done", "version": 3, "ops": [], "graph_changed": False}

    monkeypatch.setattr(routes, "graph_chat_main", fake_main)
    result = asyncio.run(routes.graph_intent(
        "g1", routes.IntentBody(request="hello", agent_id="agent-x"), 7))
    assert seen == {"graph_uid": "g1", "content": "hello", "agent_id": "agent-x", "user_id": 7}
    assert result["graph_uid"] == "g1"
    assert result["base_version"] == 3
    assert result["legacy_route"] == "/intent"
    assert result["usage"] == {}
    assert result["reply"] == "done"
