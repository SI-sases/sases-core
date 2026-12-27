import sys
from pathlib import Path

sys.path.insert(0, "/root/sases-unified")
from core.services.node_identity_service import ensure_identity

p = Path("/root/sases-unified/core/bootstrap.py")
s = p.read_text(encoding="utf-8")
marker = "async def periodic_rescue_maintenance():"
block = '''async def periodic_node_trust_heartbeat():
    """Keep the local node's trust heartbeat fresh so an official trust hub does not degrade."""
    from pathlib import Path
    from .services import node_trust_service
    from .services.node_identity_service import ensure_identity
    while True:
        try:
            node_id = str(ensure_identity(Path(".")).get("node_id") or "")
            if node_id:
                await asyncio.to_thread(node_trust_service.heartbeat, node_id)
        except Exception as exc:
            print(f"[node-trust-heartbeat] {exc}")
        await asyncio.sleep(30)


'''
if "async def periodic_node_trust_heartbeat" not in s:
    if marker not in s:
        raise SystemExit("marker missing")
    s = s.replace(marker, block + marker, 1)
    p.write_text(s, encoding="utf-8")
    print("FUNCTION_INSERTED")
else:
    print("FUNCTION_EXISTS")

marker2 = "    _background_tasks.append(asyncio.create_task(periodic_source_vesting()))"
line2 = marker2 + "\n    _background_tasks.append(asyncio.create_task(periodic_node_trust_heartbeat()))"
if "periodic_node_trust_heartbeat()" not in s:
    if marker2 not in s:
        raise SystemExit("task marker missing")
    s = s.replace(marker2, line2, 1)
    p.write_text(s, encoding="utf-8")
    print("TASK_INSERTED")
else:
    print("TASK_EXISTS")
