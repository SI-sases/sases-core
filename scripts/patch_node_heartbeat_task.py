from pathlib import Path
p = Path("/root/sases-unified/core/bootstrap.py")
s = p.read_text(encoding="utf-8")
marker = "    _background_tasks.append(asyncio.create_task(periodic_source_vesting()))"
line = marker + "\n    _background_tasks.append(asyncio.create_task(periodic_node_trust_heartbeat()))"
if "create_task(periodic_node_trust_heartbeat())" in s:
    print("TASK_EXISTS")
elif marker not in s:
    print("TASK_MARKER_MISSING")
else:
    s = s.replace(marker, line, 1)
    p.write_text(s, encoding="utf-8")
    print("TASK_INSERTED")
