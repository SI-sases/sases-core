"""Reusable identity-only characters for node-editor game graphs.

Characters are not pets: they have no rarity, stats, element, or race.  Only
pets keep those game attributes.  The library is intentionally small and
static so it can be used by node graphs and projected onto Wisdom without
depending on user-owned nodes.
"""
from __future__ import annotations

CHARACTERS = tuple(
    {
        "node_uid": "si.character.%02d" % i,
        "id": "%02d" % i,
        "name": "云宠角色 %02d" % i,
        "avatar": "/static/assets/wisdom/users/%d.webp" % i,
    }
    for i in range(1, 15)
)

BY_NODE = {item["node_uid"]: item for item in CHARACTERS}


def get(node_uid: str) -> dict | None:
    return BY_NODE.get(str(node_uid or ""))
