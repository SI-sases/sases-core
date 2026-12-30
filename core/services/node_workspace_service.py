"""Local-first node workspace. User content stays on the user's machine."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sqlite3
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

from jose import JWTError, jwt

from core.services import artifact_kind_service

SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def root() -> Path:
    configured = (os.environ.get("SASES_NODE_WORKSPACE") or "").strip()
    base = Path(configured) if configured else (Path("data") / "node_workspace")
    return base.resolve()


def system_nodes_path() -> Path:
    configured = (os.environ.get("SASES_SYSTEM_NODES_FILE") or "").strip()
    return Path(configured) if configured else (Path("data") / "system_nodes.json")


def get_system_node(kind: str) -> str:
    kind = str(kind or "").strip().lower()
    if not SAFE_ID.match(kind):
        return ""
    try:
        data = json.loads(system_nodes_path().read_text(encoding="utf-8"))
        return str(data.get(kind) or "")
    except Exception:
        return ""


def set_system_node(kind: str, node_uid: str) -> str:
    kind = str(kind or "").strip().lower()
    node_uid = str(node_uid or "").strip()
    if not SAFE_ID.match(kind):
        raise ValueError("invalid system node kind")
    if not node_uid:
        raise ValueError("node_uid required")
    path = system_nodes_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    data[kind] = node_uid
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return node_uid


def user_dir(sases_id: str) -> Path:
    if not SAFE_ID.match(sases_id or ""):
        raise ValueError("invalid sases_id")
    p = root() / sases_id
    p.mkdir(parents=True, exist_ok=True)
    (p / "graphs").mkdir(exist_ok=True)
    (p / "assets").mkdir(exist_ok=True)
    return p


def info(sases_id: str) -> dict:
    p = user_dir(sases_id)
    graphs = sorted(x.stem for x in (p / "graphs").glob("*.json"))
    return {"sases_id": sases_id, "path": str(p), "graphs": graphs}


def save_graph(sases_id: str, graph_uid: str, graph: dict, name: str = "", version: int = 1) -> dict:
    if not SAFE_ID.match(graph_uid or ""):
        raise ValueError("invalid graph_uid")
    p = user_dir(sases_id)
    path = p / "graphs" / (graph_uid + ".json")
    payload = {"graph_uid": graph_uid, "owner": sases_id, "name": name, "version": int(version), "graph": graph}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    manifest = {"graph_uid": graph_uid, "owner": sases_id, "name": name, "version": int(version), "file": str(path.name)}
    (p / "manifest.json").write_text(json.dumps({"graphs": [manifest]}, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"path": str(path), "manifest": str(p / "manifest.json")}


def _ensure_manifest_table() -> None:
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_manifests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                node_uid TEXT UNIQUE NOT NULL,
                owner_sases_id TEXT NOT NULL,
                graph_uid TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                node_type TEXT NOT NULL DEFAULT 'user',
                version INTEGER NOT NULL DEFAULT 1,
                content_hash TEXT NOT NULL,
                availability TEXT NOT NULL DEFAULT 'local',
                visibility TEXT NOT NULL DEFAULT 'public',
                manifest_json TEXT NOT NULL DEFAULT '{}',
                published_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        try:
            cur.execute("ALTER TABLE node_manifests ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public'")
        except Exception:
            pass


def _node_identity() -> tuple[str, str]:
    from core.services import node_identity_service
    from core.node import identity
    from pathlib import Path as _P
    ident = node_identity_service.ensure_identity(_P("."))
    node_id = str(ident.get("node_id") or "local")
    return node_id, identity.get_public_key_b64(node_id)


def _sign_manifest(manifest: dict) -> dict:
    from core.node import identity
    node_id, pub = _node_identity()
    body = json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8")
    sig = identity.sign(node_id, body)
    return {**manifest, "node_id": node_id, "public_key": pub, "signature": sig}


def verify_manifest(manifest: dict) -> bool:
    if not manifest.get("signature") or not manifest.get("public_key"):
        return False
    from core.node import identity
    body = {k: v for k, v in manifest.items() if k not in ("signature", "public_key", "node_id")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return identity.verify(str(manifest.get("public_key")), str(manifest.get("signature")), raw)


def _require_publish_ready(sases_id: str, graph_uid: str, graph: dict) -> None:
    """Only a complete, successfully executed graph may become a public node."""
    from core.db import db_cursor

    nodes = graph.get("nodes") if isinstance(graph, dict) else None
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("节点项目为空，不能发布")
    if not any(str(n.get("node_type") or "") == "si.output" for n in nodes):
        raise ValueError("需要至少一个输出节点才能发布")
    with db_cursor() as cur:
        row = cur.execute("SELECT id FROM users WHERE sases_id=?", (sases_id,)).fetchone()
        g = cur.execute("SELECT updated_at FROM node_graphs WHERE owner_sases_id=? AND graph_uid=?", (sases_id, graph_uid)).fetchone()
        runs = []
        if cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='node_graph_runs'").fetchone():
            runs = [dict(r) for r in cur.execute("SELECT * FROM node_graph_runs WHERE user_id=? AND graph_uid=? ORDER BY id DESC LIMIT 5",
                                                   (int(row["id"]) if row else -1, graph_uid)).fetchall()]
    if not row:
        raise ValueError("发布者账号不存在")
    if not runs:
        raise ValueError("请先运行节点项目，运行成功后才能发布")
    latest = runs[0]
    if str(latest.get("status") or "") != "completed":
        raise ValueError("最近一次运行未完成，不能发布")
    finished = str(latest.get("finished_at") or "")
    updated = str(g["updated_at"] or "") if g else ""
    if updated and finished and finished < updated:
        raise ValueError("节点项目在运行后已修改，请重新运行后再发布")
    try:
        results = json.loads(latest.get("result_json") or "[]")
    except Exception:
        results = []
    if not any(isinstance(r, dict) and r.get("ok") and r.get("final") for r in results):
        raise ValueError("运行没有产生最终输出，不能发布")


MEDIA_KINDS = artifact_kind_service.KIND_EXTS
MEDIA_MIME = artifact_kind_service.KIND_MIME
MEDIA_MIME_BY_EXT = artifact_kind_service.MIME_BY_EXT


def _media_mime(path: Path, kind: str) -> str:
    return artifact_kind_service.mime_for(str(path), kind)


MEDIA_TOKEN_SCOPE = "sases.node.media"
MEDIA_TOKEN_TTL = 3600


def media_token(reader_sases_id: str, node_uid: str, media_id: str, expires: int = MEDIA_TOKEN_TTL) -> str:
    from core.security import SECRET_KEY
    now = int(time.time())
    return jwt.encode({
        "sub": str(reader_sases_id or ""), "node": str(node_uid or ""),
        "media": str(media_id or ""), "scope": MEDIA_TOKEN_SCOPE,
        "iat": now, "exp": now + int(expires),
    }, SECRET_KEY, algorithm="HS256")


def verify_media_token(token: str, node_uid: str, media_id: str) -> str:
    from core.security import SECRET_KEY
    if not token:
        raise PermissionError("media token required")
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
    except JWTError:
        raise PermissionError("invalid media token")
    if (str(payload.get("scope") or "") != MEDIA_TOKEN_SCOPE
            or str(payload.get("node") or "") != str(node_uid)
            or str(payload.get("media") or "") != str(media_id)):
        raise PermissionError("invalid media token")
    return str(payload.get("sub") or "")
MEDIA_URL_PREFIX = "/node-workspace/media/"


def _media_kind_of(path: str) -> str:
    return artifact_kind_service.kind_for(path)


def _collect_media(results, limit: int = 24) -> list[dict]:
    """Collect typed media/model files produced by a run's results."""
    found: list[dict] = []
    seen: set[str] = set()

    def walk(value, depth: int = 0) -> None:
        if depth > 8 or len(found) >= limit:
            return
        if isinstance(value, dict):
            for key in ("output", "path", "file", "url", "result", "final", "items", "outputs", "artifacts"):
                if key in value:
                    walk(value.get(key), depth + 1)
            return
        if isinstance(value, list):
            for item in value:
                walk(item, depth + 1)
            return
        if not isinstance(value, str):
            return
        raw = value.strip()
        kind = _media_kind_of(raw)
        if not kind:
            return
        try:
            fp = Path(raw)
            if not fp.is_absolute():
                fp = Path(".") / raw
            if not fp.is_file():
                return
            size = fp.stat().st_size
        except Exception:
            return
        if size <= 0:
            return
        key = str(fp.resolve())
        if key in seen:
            return
        seen.add(key)
        found.append({"kind": kind, "path": key, "size": int(size),
                      "mime": _media_mime(fp, kind), "name": fp.name,
                      "viewer": artifact_kind_service.viewer_for(key, kind)})

    walk(results)
    return found


def latest_run_media(sases_id: str, graph_uid: str) -> list[dict]:
    """Media files produced by the most recent successful run of a graph."""
    from core.db import db_cursor
    try:
        with db_cursor() as cur:
            row = cur.execute("SELECT id FROM users WHERE sases_id=?", (sases_id,)).fetchone()
            if not row:
                return []
            if not cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='node_graph_runs'").fetchone():
                return []
            runs = cur.execute(
                "SELECT * FROM node_graph_runs WHERE user_id=? AND graph_uid=? AND status='completed' ORDER BY id DESC LIMIT 1",
                (int(row["id"]), graph_uid)).fetchall()
    except Exception:
        return []
    if not runs:
        return []
    try:
        results = json.loads(runs[0]["result_json"] or "[]")
    except Exception:
        return []
    output_results = [r for r in results if isinstance(r, dict) and r.get("type") == "si.output" and r.get("ok") is not False]
    if output_results:
        final_media = _collect_media(output_results)
        if final_media:
            return final_media
    export_types = {"si.image.export", "si.media.video.export", "si.music.audio.export",
                    "si.music.midi.export", "si.3d.export", "si.document.write", "si.capability.run"}
    export_results = [r for r in results if isinstance(r, dict) and r.get("type") in export_types and r.get("ok") is not False]
    if export_results:
        final_media = _collect_media(export_results)
        if final_media:
            return final_media
    return _collect_media(results)


def latest_run_game(sases_id: str, graph_uid: str) -> dict | None:
    """Return the game descriptor emitted by the latest successful run."""
    from core.db import db_cursor
    try:
        with db_cursor() as cur:
            row = cur.execute("SELECT id FROM users WHERE sases_id=?", (sases_id,)).fetchone()
            if not row:
                return None
            if not cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='node_graph_runs'").fetchone():
                return None
            run = cur.execute(
                "SELECT result_json FROM node_graph_runs WHERE user_id=? AND graph_uid=? AND status='completed' ORDER BY id DESC LIMIT 1",
                (int(row["id"]), graph_uid)).fetchone()
    except Exception:
        return None
    if not run:
        return None
    try:
        results = json.loads(run["result_json"] or "[]")
    except Exception:
        return None
    for result in results:
        if not isinstance(result, dict) or result.get("ok") is False:
            continue
        payload = result.get("result")
        if not isinstance(payload, dict):
            continue
        final = payload.get("final") if result.get("type") == "si.output" else payload
        if isinstance(final, dict) and final.get("kind") == "game":
            return final
    return None


def _content_block(media: list[dict], node_uid: str = "") -> dict:
    """Content metadata for a published manifest (extensible to image/audio)."""
    items = []
    for idx, m in enumerate(media):
        mid = "m%d" % idx
        viewer = m.get("viewer") or artifact_kind_service.viewer_for(str(m.get("name") or ""), m.get("kind") or "")
        items.append({"id": mid, "kind": m["kind"], "mime": m["mime"],
                      "name": m["name"], "size": m["size"], "viewer": viewer,
                      "url": MEDIA_URL_PREFIX + node_uid + "/" + mid})
    primary = next((it for it in items if it.get("kind") not in ("code", "text")), None)
    if primary is None:
        primary = items[0] if items else None
    return {"type": (primary["kind"] if primary else "none"), "items": items,
            "primary": primary["id"] if primary else "",
            "presentation": artifact_kind_service.presentation_for(
                primary["kind"], primary.get("viewer") or "") if primary else "none",
            "runtime": artifact_kind_service.runtime_for(
                primary["kind"], primary.get("viewer") or "") if primary else "none"}


def _signed_content(content: dict, reader_sases_id: str, node_uid: str) -> dict:
    if not isinstance(content, dict):
        return content
    for item in content.get("items") or []:
        mid = str(item.get("id") or "")
        if not mid:
            continue
        token = media_token(reader_sases_id, node_uid, mid)
        item["url"] = (MEDIA_URL_PREFIX + quote(node_uid, safe="") + "/" + quote(mid, safe="")
                       + "?token=" + quote(token, safe=""))
    return content


def _media_registry_path(sases_id: str, graph_uid: str) -> Path:
    p = user_dir(sases_id) / "published"
    p.mkdir(exist_ok=True)
    return p / (graph_uid + ".media.json")


def _save_media_registry(sases_id: str, graph_uid: str, media: list[dict]) -> None:
    path = _media_registry_path(sases_id, graph_uid)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"graph_uid": graph_uid, "owner_sases_id": sases_id, "media": media},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _load_media_registry(sases_id: str, graph_uid: str) -> list[dict]:
    path = _media_registry_path(sases_id, graph_uid)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    media = data.get("media") if isinstance(data, dict) else None
    return media if isinstance(media, list) else []


def resolve_media(node_uid: str, media_id: str, reader_sases_id: str = "") -> tuple[Path, str]:
    """Resolve a published content media item after token, visibility and entitlement checks."""
    m = get_manifest(node_uid)
    if not m:
        raise KeyError("manifest not found")
    owner = str(m.get("owner_sases_id") or "")
    if reader_sases_id != owner and str(m.get("visibility") or "public") != "public":
        raise PermissionError("manifest is private")
    try:
        from core.services import market_order_service
        if (reader_sases_id != owner and market_order_service.is_paid_node(node_uid)
                and not market_order_service.has_entitlement(reader_sases_id, node_uid)):
            raise PermissionError("node purchase required")
    except PermissionError:
        raise
    except Exception:
        pass
    graph_uid = str(m.get("graph_uid") or "")
    for idx, item in enumerate(_load_media_registry(owner, graph_uid)):
        if str(item.get("id") or ("m%d" % idx)) == str(media_id):
            fp = Path(str(item.get("path") or ""))
            if fp.is_file():
                return fp, str(item.get("mime") or "application/octet-stream")
    raise KeyError("media not found")


def _ensure_review_table() -> None:
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS node_reviews(
            node_uid TEXT PRIMARY KEY,
            owner_sases_id TEXT NOT NULL,
            node_kind TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            requested_at TEXT NOT NULL,
            reviewed_at TEXT NOT NULL DEFAULT '',
            reviewer_sases_id TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT ''
        )""")


def _submit_review(node_uid: str, owner_sases_id: str, node_kind: str) -> None:
    from core.db import db_cursor
    _ensure_review_table()
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO node_reviews(node_uid,owner_sases_id,node_kind,status,requested_at,reviewed_at,reviewer_sases_id,note) "
            "VALUES(?,?,?,'pending',?,'','','') "
            "ON CONFLICT(node_uid) DO UPDATE SET owner_sases_id=excluded.owner_sases_id,node_kind=excluded.node_kind,"
            "status='pending',requested_at=excluded.requested_at,reviewed_at='',reviewer_sases_id='',note=''",
            (node_uid, owner_sases_id, node_kind, now),
        )


def list_reviews(status: str = "pending", limit: int = 100) -> list[dict]:
    from core.db import db_cursor
    _ensure_review_table()
    with db_cursor() as cur:
        if status and status != "all":
            rows = cur.execute("SELECT * FROM node_reviews WHERE status=? ORDER BY requested_at DESC LIMIT ?",
                               (status, int(limit))).fetchall()
        else:
            rows = cur.execute("SELECT * FROM node_reviews ORDER BY requested_at DESC LIMIT ?", (int(limit),)).fetchall()
        return [dict(r) for r in rows]


def review_node(node_uid: str, action: str, reviewer_sases_id: str, note: str = "") -> dict:
    from core.db import db_cursor
    from core.services import market_listing_service, node_asset_store
    _ensure_review_table()
    with db_cursor() as cur:
        row = cur.execute("SELECT * FROM node_reviews WHERE node_uid=?", (node_uid,)).fetchone()
    if not row:
        raise KeyError("review not found")
    review = dict(row)
    if review.get("status") != "pending":
        raise ValueError("review is not pending")
    owner = str(review.get("owner_sases_id") or "")
    graph_uid = _graph_uid(node_uid)
    manifest_path = user_dir(owner) / "published" / (graph_uid + ".json")
    if not manifest_path.is_file():
        raise KeyError("manifest not found")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    action = str(action or "").strip().lower()
    if action == "approve":
        manifest["review_status"] = "approved"
        manifest = _sign_manifest(manifest)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        node_asset_store.approve(node_uid)
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE node_graphs SET status='published',updated_at=? WHERE owner_sases_id=? AND graph_uid=?",
                        (time.strftime("%Y-%m-%dT%H:%M:%S"), owner, graph_uid))
        listing = None
        price = float(manifest.get("price") or 0)
        if price > 0:
            listing = market_listing_service.set_price(owner, node_uid, price)
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE node_reviews SET status='approved',reviewed_at=?,reviewer_sases_id=?,note=? WHERE node_uid=?",
                        (time.strftime("%Y-%m-%dT%H:%M:%S"), reviewer_sases_id, note, node_uid))
        _mark_publish_attempts_for_review(owner, graph_uid, "approved")
        return {"ok": True, "node_uid": node_uid, "review_status": "approved", "listing": listing}
    if action == "reject":
        manifest["review_status"] = "rejected"
        manifest = _sign_manifest(manifest)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        node_asset_store.unpublish(node_uid)
        try:
            market_listing_service.close_active_for_node(owner, node_uid)
        except Exception:
            pass
        try:
            from core.services import market_order_service, credit_stake_service
            if not market_order_service.has_orders_for_node(node_uid):
                with db_cursor() as cur:
                    cur.execute("SELECT id FROM users WHERE sases_id=?", (owner,))
                    owner_row = cur.fetchone()
                if owner_row:
                    credit_stake_service.release_for_node(int(owner_row["id"]), node_uid, force=True)
        except Exception:
            pass
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE node_graphs SET status='draft',updated_at=? WHERE owner_sases_id=? AND graph_uid=?",
                        (time.strftime("%Y-%m-%dT%H:%M:%S"), owner, graph_uid))
            cur.execute("UPDATE node_reviews SET status='rejected',reviewed_at=?,reviewer_sases_id=?,note=? WHERE node_uid=?",
                        (time.strftime("%Y-%m-%dT%H:%M:%S"), reviewer_sases_id, note, node_uid))
        _mark_publish_attempts_for_review(owner, graph_uid, "rejected")
        return {"ok": True, "node_uid": node_uid, "review_status": "rejected"}
    raise ValueError("invalid review action")


def publish_preflight(sases_id: str, graph_uid: str, graph: dict) -> dict:
    """Read-only publish readiness check. Never writes manifests, stakes or reviews."""
    blockers = []
    try:
        _require_publish_ready(sases_id, graph_uid, graph)
    except ValueError as exc:
        blockers.append(str(exc))
    latest = {}
    try:
        from core.db import db_cursor
        with db_cursor() as cur:
            row = cur.execute("SELECT id FROM users WHERE sases_id=?", (sases_id,)).fetchone()
            if row and cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='node_graph_runs'").fetchone():
                r = cur.execute(
                    "SELECT run_id,status,created_at,finished_at FROM node_graph_runs "
                    "WHERE user_id=? AND graph_uid=? ORDER BY id DESC LIMIT 1",
                    (int(row["id"]), graph_uid),
                ).fetchone()
                if r:
                    latest = dict(r)
    except Exception as exc:
        blockers.append("publish state unavailable: " + str(exc)[:200])
    try:
        digest = hashlib.sha256(json.dumps(graph or {}, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    except Exception:
        digest = ""
    return {
        "ok": not blockers,
        "graph_uid": graph_uid,
        "graph_version": int(graph.get("version") or 1) if isinstance(graph, dict) else 1,
        "latest_run": latest,
        "blockers": blockers,
        "content_hash": digest,
    }


def _ensure_publish_attempt_table() -> None:
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS node_publish_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_sases_id TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                graph_uid TEXT NOT NULL,
                graph_version INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'started',
                result_json TEXT NOT NULL DEFAULT '{}',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(owner_sases_id, idempotency_key)
            )
        """)


def _get_publish_attempt(sases_id: str, idempotency_key: str) -> dict:
    from core.db import db_cursor
    with db_cursor() as cur:
        row = cur.execute(
            "SELECT * FROM node_publish_attempts WHERE owner_sases_id=? AND idempotency_key=?",
            (sases_id, idempotency_key),
        ).fetchone()
        return dict(row) if row else {}


def _begin_publish_attempt(sases_id: str, idempotency_key: str, graph_uid: str, graph_version: int) -> int:
    from core.db import db_cursor
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO node_publish_attempts(owner_sases_id,idempotency_key,graph_uid,"
            "graph_version,status,result_json,error,created_at,updated_at) "
            "VALUES(?,?,?,?,'started','{}','',?,?)",
            (sases_id, idempotency_key, graph_uid, int(graph_version), now, now),
        )
        return int(cur.lastrowid)


def _finish_publish_attempt(attempt_id: int, status: str, result: dict | None = None, error: str = "") -> None:
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE node_publish_attempts SET status=?,result_json=?,error=?,updated_at=? WHERE id=?",
            (status, json.dumps(result or {}, ensure_ascii=False), str(error)[:2000],
             time.strftime("%Y-%m-%dT%H:%M:%S"), int(attempt_id)),
        )


def _mark_publish_attempts_for_review(sases_id: str, graph_uid: str, review_status: str) -> None:
    """Propagate review decisions to pending publish attempts, not just the manifest."""
    from core.db import db_cursor
    _ensure_publish_attempt_table()
    with db_cursor(commit=True) as cur:
        rows = cur.execute(
            "SELECT id,result_json FROM node_publish_attempts "
            "WHERE owner_sases_id=? AND graph_uid=? AND status='pending_review'",
            (str(sases_id), str(graph_uid)),
        ).fetchall()
        for row in rows:
            try:
                result = json.loads(row["result_json"] or "{}")
            except Exception:
                result = {}
            result["review_status"] = review_status
            cur.execute(
                "UPDATE node_publish_attempts SET status=?,result_json=?,updated_at=? WHERE id=?",
                (review_status, json.dumps(result, ensure_ascii=False),
                 time.strftime("%Y-%m-%dT%H:%M:%S"), int(row["id"])),
            )


def publish_graph(sases_id: str, graph_uid: str, graph: dict, name: str = "", version: int = 1,
                  visibility: str = "public", allowed_callers: list[str] | None = None,
                  node_kind: str = "user", stake_credits: float = 0.0, price: float = 0.0,
                  idempotency_key: str = "", cover_url: str = "", discoverable: bool = True) -> dict:
    """Publish with an optional per-owner idempotency key.

    A completed key replays the stored result. A started/failed key is not
    retried implicitly; callers must use a new key after reviewing the previous
    outcome. A key is scoped to the owner, not to a single graph version.
    """
    _ensure_manifest_table()
    _ensure_publish_attempt_table()
    key = str(idempotency_key or "").strip()
    if not key:
        return _publish_graph_impl(
            sases_id, graph_uid, graph, name, version, visibility, allowed_callers,
            node_kind, stake_credits, price, cover_url=cover_url, discoverable=discoverable)
    existing = _get_publish_attempt(sases_id, key)
    if existing:
        if existing.get("status") in ("completed", "pending_review", "approved", "rejected"):
            result = json.loads(existing.get("result_json") or "{}")
            result["idempotent_replay"] = True
            result["idempotency_key"] = key
            return result
        raise ValueError("publish attempt already in progress or failed; use a new idempotency_key")
    try:
        attempt_id = _begin_publish_attempt(sases_id, key, graph_uid, int(version))
    except sqlite3.IntegrityError as exc:
        raise ValueError("publish attempt already exists for this idempotency_key") from exc
    try:
        result = _publish_graph_impl(
            sases_id, graph_uid, graph, name, version, visibility, allowed_callers,
            node_kind, stake_credits, price, cover_url=cover_url, discoverable=discoverable)
    except Exception as exc:
        _finish_publish_attempt(attempt_id, "failed", error=str(exc))
        raise
    attempt_status = "pending_review" if str(result.get("review_status") or "") == "pending" else "completed"
    _finish_publish_attempt(attempt_id, attempt_status, result=result)
    result["idempotency_key"] = key
    return result


def _publish_graph_impl(sases_id: str, graph_uid: str, graph: dict, name: str = "", version: int = 1, visibility: str = "public", allowed_callers: list[str] | None = None, node_kind: str = "user", stake_credits: float = 0.0, price: float = 0.0, cover_url: str = "", discoverable: bool = True) -> dict:
    _ensure_manifest_table()
    _require_publish_ready(sases_id, graph_uid, graph)
    node_uid = "u." + sases_id + "." + graph_uid
    kind = str(node_kind or "user").strip().lower() or "user"
    price = float(price or 0)
    if price < 0:
        raise ValueError("invalid price")
    try:
        from core.services import node_kind_service
        policies = {k["name"]: k for k in node_kind_service.list_kinds()}
    except Exception as exc:
        raise ValueError("node kind service unavailable") from exc
    policy = policies.get(kind)
    if (kind == "official" or kind not in ("user", "merchant", "game", "mini", "exchange")
            or not policy or not policy.get("enabled")):
        raise ValueError("invalid or disabled node kind")
    review_required = bool(policy.get("requires_review"))
    review_status = "pending" if review_required else "approved"
    if policy.get("requires_stake"):
        from core.services import credit_stake_service
        from core.db import db_cursor
        with db_cursor() as cur:
            cur.execute("SELECT id FROM users WHERE sases_id=?", (sases_id,))
            owner_row = cur.fetchone()
        if not owner_row:
            raise ValueError("owner not found")
        owner_id = int(owner_row["id"])
        if not credit_stake_service.has_active_stake(owner_id, node_uid):
            amount = float(stake_credits or 0)
            if amount <= 0:
                raise ValueError(kind + " node requires stake credits")
            credit_stake_service.create(owner_id, amount, 30, node_uid, kind + " content stake")
    try:
        from core.services import node_catalog_service
        node_catalog_service.create_user_node(sases_id, graph_uid, name or node_uid)
    except Exception:
        pass
    payload = json.dumps(graph, ensure_ascii=False, sort_keys=True).encode("utf-8")
    content_hash = hashlib.sha256(payload).hexdigest()
    manifest_path = user_dir(sases_id) / "published"
    manifest_path.mkdir(exist_ok=True)
    manifest = {
        "node_uid": node_uid, "owner_sases_id": sases_id, "graph_uid": graph_uid,
        "title": name or node_uid, "node_type": kind, "node_kind": kind, "version": int(version),
        "content_hash": content_hash, "availability": "local", "visibility": visibility,
        "price": price, "review_status": review_status,
        "discoverable": bool(discoverable),
    }
    cover_url = str(cover_url or "").strip()
    if not cover_url:
        try:
            old_manifest = json.loads((manifest_path / (graph_uid + ".json")).read_text(encoding="utf-8"))
            cover_url = str(old_manifest.get("cover_url") or "").strip()
        except Exception:
            pass
    if cover_url and not cover_url.startswith("/uploads/"):
        raise ValueError("invalid cover_url")
    if cover_url:
        manifest["cover_url"] = cover_url
    if allowed_callers:
        manifest["allowed_callers"] = [str(item) for item in allowed_callers if str(item).strip()]
    media = latest_run_media(sases_id, graph_uid)
    game = latest_run_game(sases_id, graph_uid)
    if game:
        manifest["content"] = {"type": "game", "items": [], "primary": "",
                               "presentation": "game", "runtime": "game", "game": game}
    else:
        manifest["content"] = _content_block(media, node_uid)
    try:
        _save_media_registry(sases_id, graph_uid, media)
    except Exception:
        pass
    manifest = _sign_manifest(manifest)
    (manifest_path / (graph_uid + ".json")).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if review_required:
        _submit_review(node_uid, sases_id, kind)
        try:
            from core.services import market_listing_service
            market_listing_service.close_active_for_node(sases_id, node_uid)
        except Exception:
            pass
    snapshot = {"graph_uid": graph_uid, "owner_sases_id": sases_id, "version": int(version),
                "content_hash": content_hash, "graph": graph}
    (manifest_path / f"{graph_uid}.v{int(version)}.graph.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    from core.db import db_cursor
    try:
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE node_graphs SET status=?,updated_at=? WHERE owner_sases_id=? AND graph_uid=?",
                        ("pending_review" if review_required else "published",
                         time.strftime("%Y-%m-%dT%H:%M:%S"), sases_id, graph_uid))
    except Exception:
        pass
    try:
        from core.services import node_asset_store
        node_asset_store.upsert({"node_uid": node_uid, "owner_sases_id": sases_id, "scope": "user", "title": manifest["title"],
                                 "visibility": visibility, "version": int(version), "content_hash": content_hash,
                                 "signature": manifest.get("signature", ""), "availability": "local",
                                 "published": not review_required, "node_type": kind})
        asset = node_asset_store.get(node_uid) or {}
        from core.services import node_manifest_projection_service
        node_manifest_projection_service.project_asset(asset)
    except Exception:
        pass
    listing = None
    if price > 0 and not review_required:
        try:
            from core.services import market_listing_service
            listing = market_listing_service.set_price(sases_id, node_uid, price)
        except Exception as exc:
            raise ValueError("listing failed: " + str(exc)[:200]) from exc
    try:
        from core.services import hive_event_service
        eid = "node_manifest:" + node_uid + ":" + str(int(version))
        hive_event_service.enqueue({"event_id": eid, "idempotency_key": eid, "origin_node": sases_id,
            "aggregate_type": "node_manifest", "aggregate_id": node_uid, "sequence": int(version),
            "payload": manifest})
    except Exception:
        pass
    try:
        from core import wisdom_directory_client
        wisdom_directory_client.publish_manifest(manifest)
    except Exception:
        pass
    return {"manifest": manifest, "path": str(manifest_path / (graph_uid + ".json")),
            "listing": listing, "review_status": review_status}


def unpublish_graph(sases_id: str, graph_uid: str) -> dict:
    _ensure_manifest_table()
    node_uid = "u." + sases_id + "." + graph_uid
    from core.db import db_cursor
    from core.services import node_asset_store
    asset = node_asset_store.get(node_uid)
    if not asset or str(asset.get("owner_sases_id") or "") != sases_id:
        raise ValueError("node not found")
    node_asset_store.unpublish(node_uid)
    try:
        with db_cursor(commit=True) as cur:
            cur.execute("DELETE FROM node_manifests WHERE node_uid=? AND owner_sases_id=?", (node_uid, sases_id))
    except Exception:
        pass
    try:
        (user_dir(sases_id) / "published" / (graph_uid + ".json")).unlink(missing_ok=True)
    except Exception:
        pass
    try:
        from core.services import market_listing_service
        market_listing_service.close_active_for_node(sases_id, node_uid)
    except Exception:
        pass
    stake_released = []
    try:
        from core.services import market_order_service
        if not market_order_service.has_orders_for_node(node_uid):
            from core.services import credit_stake_service
            with db_cursor() as cur:
                cur.execute("SELECT id FROM users WHERE sases_id=?", (sases_id,))
                owner_row = cur.fetchone()
            if owner_row:
                stake_released = credit_stake_service.release_for_node(int(owner_row["id"]), node_uid, force=True)
    except Exception:
        pass
    try:
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE node_graphs SET status='draft',updated_at=? WHERE owner_sases_id=? AND graph_uid=?",
                        (time.strftime("%Y-%m-%dT%H:%M:%S"), sases_id, graph_uid))
    except Exception:
        pass
    try:
        from core import wisdom_directory_client
        wisdom_directory_client.unpublish(node_uid)
    except Exception:
        pass
    return {"ok": True, "node_uid": node_uid, "status": "unpublished",
            "stake_released": [str(item.get("stake_id") or "") for item in stake_released]}


def _published_snapshot(owner: str, graph_uid: str, version: int) -> dict | None:
    path = user_dir(owner) / "published" / f"{graph_uid}.v{int(version)}.graph.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    graph = data.get("graph") if isinstance(data, dict) else None
    return graph if isinstance(graph, dict) else None


def _graph_uid(node_uid: str) -> str:
    parts = str(node_uid or "").split(".")
    return parts[2] if len(parts) >= 3 else ""


def _asset_manifest(asset: dict) -> dict:
    node_uid = str(asset.get("node_uid") or "")
    owner = str(asset.get("owner_sases_id") or "")
    graph_uid = _graph_uid(node_uid)
    manifest = {}
    try:
        path = user_dir(owner) / "published" / (graph_uid + ".json")
        if path.is_file():
            manifest = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        manifest = {}
    if not manifest:
        manifest = {"node_uid": node_uid, "owner_sases_id": owner, "graph_uid": graph_uid,
                    "title": asset.get("title", node_uid), "node_type": asset.get("node_type", "user"),
                    "version": int(asset.get("version") or 1), "content_hash": asset.get("content_hash", ""),
                    "availability": asset.get("availability", "local"), "visibility": asset.get("visibility", "public")}
    return manifest


def _asset_row(asset: dict) -> dict:
    manifest = _asset_manifest(asset)
    return {"node_uid": asset.get("node_uid"), "owner_sases_id": asset.get("owner_sases_id", ""),
            "graph_uid": manifest.get("graph_uid") or _graph_uid(asset.get("node_uid", "")),
            "title": asset.get("title", manifest.get("title", "")), "node_type": asset.get("node_type", "user"),
            "node_kind": manifest.get("node_kind") or asset.get("node_type") or "user",
            "review_status": manifest.get("review_status") or "approved",
            "version": int(asset.get("version") or 1), "content_hash": asset.get("content_hash", ""),
            "availability": asset.get("availability", "local"), "visibility": asset.get("visibility", "public"),
            "published_at": asset.get("updated_at", ""), "updated_at": asset.get("updated_at", ""),
            "cover_url": manifest.get("cover_url", ""),
            "content": manifest.get("content") or {"type": "none", "items": [], "primary": ""},
            "manifest": manifest}


def list_manifests(sases_id: str) -> list[dict]:
    from core.services import node_asset_store
    rows = [a for a in node_asset_store.list_for(sases_id) if a.get("published") and a.get("owner_sases_id") == sases_id]
    return [_asset_row(a) for a in rows]


def _owner_profile(sases_id: str) -> dict:
    from core.db import db_cursor
    with db_cursor() as cur:
        row = cur.execute(
            "SELECT username,sases_id,signature FROM users WHERE sases_id=? LIMIT 1",
            (str(sases_id or ""),),
        ).fetchone()
    if not row:
        return {}
    return {"sases_id": str(row["sases_id"] or ""), "name": str(row["username"] or row["sases_id"] or ""),
            "signature": str(row["signature"] or "")}


_TEST_ACCOUNT_RE = re.compile(
    r"(^|[_\-\s])(test|tests|qa|qas|qatest|smoke|accept|acceptance|remote|route|probe|demo|mock|nodea)([_\-\s0-9]|$)|^ass\d+$|sases_hk_service",
    re.IGNORECASE,
)


def _is_real_content_node(row: dict) -> bool:
    kind = str(row.get("node_kind") or row.get("node_type") or "").lower()
    if kind in ("task", "demo", "fake"):
        return False
    content = row.get("content") if isinstance(row.get("content"), dict) else {}
    items = content.get("items") if isinstance(content.get("items"), list) else []
    return bool(items)


def _public_real_nodes(owner_sases_id: str = "") -> list[dict]:
    from core.services import node_asset_store
    rows = node_asset_store.list_published()
    out = []
    for asset in rows:
        node = _asset_row(asset)
        if not _is_real_content_node(node):
            continue
        if (node.get("manifest") or {}).get("discoverable") is False:
            continue
        owner = str(node.get("owner_sases_id") or "")
        if not owner or (owner_sases_id and owner != str(owner_sases_id)):
            continue
        profile = _owner_profile(owner)
        if not profile:
            continue
        if _TEST_ACCOUNT_RE.search(str(profile.get("name") or "")):
            continue
        node["owner"] = profile
        out.append(node)
    return out


def recommend(sases_id: str, limit: int = 20) -> list[dict]:
    import random
    rows = _public_real_nodes()
    random.shuffle(rows)
    return rows[:int(limit)]


def explorers(sases_id: str, limit: int = 50) -> list[dict]:
    import random
    nodes = _public_real_nodes()
    by_owner = {}
    for node in nodes:
        owner = node.get("owner") or {}
        sid = str(owner.get("sases_id") or "")
        if not sid:
            continue
        if sid not in by_owner:
            by_owner[sid] = {"sases_id": sid, "name": owner.get("name") or sid,
                             "signature": owner.get("signature") or "", "node_count": 0,
                             "nodes": []}
        by_owner[sid]["node_count"] += 1
        if len(by_owner[sid]["nodes"]) < 6:
            by_owner[sid]["nodes"].append({"node_uid": node.get("node_uid"),
                                            "title": node.get("title") or "",
                                            "node_kind": node.get("node_kind") or "user"})
    out = list(by_owner.values())
    random.shuffle(out)
    return out[:int(limit)]


def user_space(sases_id: str, viewer_sases_id: str = "") -> dict:
    profile = _owner_profile(sases_id)
    if not profile:
        return {}
    nodes = []
    for node in _public_real_nodes(sases_id):
        # Never expose private/unlisted content, even to the owner's public page.
        if str(node.get("visibility") or "public") != "public":
            continue
        nodes.append(node)
    return {"profile": profile, "nodes": nodes}


def get_manifest(node_uid: str) -> dict | None:
    from core.services import node_asset_store
    asset = node_asset_store.get(node_uid)
    if not asset or not asset.get("published"):
        return None
    return _asset_row(asset)


def set_cover(sases_id: str, graph_uid: str, cover_url: str) -> dict:
    """Update only the presentation cover of an already-published node."""
    node_uid = "u." + sases_id + "." + graph_uid
    row = get_manifest(node_uid)
    if not row or str(row.get("owner_sases_id") or "") != sases_id:
        raise KeyError("manifest not found")
    manifest = dict(row.get("manifest") or {})
    cover_url = str(cover_url or "").strip()
    if cover_url and not cover_url.startswith("/uploads/"):
        raise ValueError("invalid cover_url")
    manifest = {k: v for k, v in manifest.items() if k not in ("node_id", "public_key", "signature")}
    if cover_url:
        manifest["cover_url"] = cover_url
    else:
        manifest.pop("cover_url", None)
    signed = _sign_manifest(manifest)
    path = user_dir(sases_id) / "published" / (graph_uid + ".json")
    path.write_text(json.dumps(signed, ensure_ascii=False, indent=2), encoding="utf-8")
    from core.db import db_cursor
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE node_assets SET signature=?,updated_at=? WHERE node_uid=?",
                    (signed.get("signature", ""), time.strftime("%Y-%m-%dT%H:%M:%S"), node_uid))
    try:
        from core.services import node_asset_store, node_manifest_projection_service
        node_manifest_projection_service.project_asset(node_asset_store.get(node_uid) or {})
    except Exception:
        pass
    return {"ok": True, "node_uid": node_uid, "cover_url": signed.get("cover_url", ""), "manifest": signed}


def _published_content(m: dict, owner: str, graph_uid: str, reader_sases_id: str) -> dict:
    """Use a manifest game payload when present; media content otherwise."""
    raw = m.get("content") if isinstance(m, dict) else None
    if isinstance(raw, dict) and str(raw.get("type") or "") == "game":
        return raw
    node_uid = str((m or {}).get("node_uid") or "")
    return _signed_content(_content_block(_load_media_registry(owner, graph_uid), node_uid), reader_sases_id, node_uid)


def read_content(reader_sases_id: str, node_uid: str, allow_directory: bool = True) -> dict:
    m = get_manifest(node_uid)
    if not m:
        raise KeyError("manifest not found")
    owner = str(m.get("owner_sases_id") or "")
    if not owner:
        raise KeyError("manifest owner missing")
    if reader_sases_id != owner and str(m.get("visibility") or "public") != "public":
        raise PermissionError("manifest is private")
    try:
        from core.services import market_order_service
        if reader_sases_id != owner and market_order_service.is_paid_node(node_uid) and not market_order_service.has_entitlement(reader_sases_id, node_uid):
            raise PermissionError("node purchase required")
    except PermissionError:
        raise
    except Exception:
        pass
    graph_uid = str(m.get("graph_uid") or "")
    snapshot = _published_snapshot(owner, graph_uid, int(m.get("version") or 1))
    if snapshot:
        content = _published_content(m, owner, graph_uid, reader_sases_id)
        return {"manifest": m, "content": content, "graph": snapshot}
    from core.services import node_graph_service
    g = node_graph_service.get_graph(owner, graph_uid)
    if g:
        content = _published_content(m, owner, graph_uid, reader_sases_id)
        return {"manifest": m, "content": content, "graph": g}
    try:
        import httpx
        from core import config as _cfg
        for peer in (_cfg.HIVE_PEERS or []):
            try:
                r = httpx.get(peer.rstrip("/") + "/node-workspace/public-content/" + node_uid, timeout=5, trust_env=False)
                if r.status_code == 200:
                    data = r.json()
                    if data.get("graph"):
                        return {"manifest": data.get("manifest") or m, "graph": data.get("graph")}
            except Exception:
                continue
    except Exception:
        pass
    if allow_directory:
        try:
            from core import wisdom_directory_client
            content = wisdom_directory_client.request_content(node_uid, reader_sases_id)
            if isinstance(content, dict) and content.get("graph"):
                return content
        except Exception:
            pass
    raise KeyError("content unavailable on this node")


def read_public_content(node_uid: str) -> dict:
    m = get_manifest(node_uid)
    if not m:
        raise KeyError("manifest not found")
    if str(m.get("visibility") or "public") != "public":
        raise KeyError("manifest is private")
    try:
        from core.services import market_order_service
        if market_order_service.is_paid_node(node_uid):
            raise KeyError("paid content requires entitlement")
    except KeyError:
        raise
    except Exception:
        pass
    owner = str(m.get("owner_sases_id") or "")
    graph_uid = str(m.get("graph_uid") or "")
    content = _published_content(m, owner, graph_uid, "")
    snapshot = _published_snapshot(owner, graph_uid, int(m.get("version") or 1))
    if snapshot:
        return {"manifest": m, "content": content, "graph": snapshot}
    from core.services import node_graph_service
    g = node_graph_service.get_graph(owner, graph_uid)
    if not g:
        raise KeyError("content unavailable")
    return {"manifest": m, "content": content, "graph": g}


def content_bundle(node_uid: str, reader_sases_id: str) -> dict:
    """Build an authenticated ZIP bundle of all published content artifacts."""
    data = read_content(reader_sases_id, node_uid)
    manifest = data.get("manifest") or {}
    items = (data.get("content") or {}).get("items") or []
    if not items:
        raise ValueError("content has no items")
    buf = io.BytesIO()
    listing = []
    used = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in items:
            mid = str(item.get("id") or "")
            path, mime = resolve_media(node_uid, mid, reader_sases_id)
            name = os.path.basename(str(item.get("name") or path.name)) or (mid + ".bin")
            if name in used:
                name = mid + "_" + name
            used.add(name)
            zf.write(path, arcname=name)
            listing.append({"id": mid, "kind": item.get("kind") or "", "name": name,
                            "size": int(item.get("size") or path.stat().st_size),
                            "mime": item.get("mime") or mime, "viewer": item.get("viewer") or "download"})
        zf.writestr("content.json", json.dumps({
            "node_uid": node_uid,
            "title": manifest.get("title") or node_uid,
            "items": listing,
        }, ensure_ascii=False, indent=2))
    return {"bytes": buf.getvalue(), "filename": (manifest.get("title") or node_uid) + ".zip"}


def apply_manifest(payload: dict) -> dict:
    _ensure_manifest_table()
    node_uid = str(payload.get("node_uid") or "")
    owner = str(payload.get("owner_sases_id") or "")
    if not node_uid or not owner:
        raise ValueError("invalid manifest")
    if payload.get("signature") and not verify_manifest(payload):
        raise ValueError("invalid manifest signature")
    from core.services import node_asset_store, node_manifest_projection_service
    old = node_asset_store.get(node_uid) or {}
    if old and str(old.get("owner_sases_id") or "") != owner:
        raise ValueError("manifest owner mismatch")
    node_asset_store.upsert({"node_uid": node_uid, "owner_sases_id": owner,
                             "scope": old.get("scope") or "user", "title": payload.get("title") or node_uid,
                             "visibility": payload.get("visibility") or "public",
                             "version": int(payload.get("version") or 1),
                             "content_hash": payload.get("content_hash") or "",
                             "signature": payload.get("signature") or "", "availability": "remote",
                             "published": True, "node_type": payload.get("node_type") or "user"})
    node_manifest_projection_service.project_asset(node_asset_store.get(node_uid) or {})
    return {"ok": True, "node_uid": node_uid}


def availability(node_uid: str) -> dict:
    try:
        m = get_manifest(node_uid)
    except KeyError:
        m = None
    if not m:
        try:
            from core import wisdom_directory_client
            for item in wisdom_directory_client.fetch_directory(200):
                if str(item.get("node_uid") or "") == node_uid:
                    return {"node_uid": node_uid, "online": bool(item.get("online")), "source": "wisdom"}
        except Exception:
            pass
        raise KeyError("manifest not found")
    if str(m.get("availability") or "") == "local":
        from core.services import node_graph_service
        g = node_graph_service.get_graph(str(m.get("owner_sases_id") or ""), str(m.get("graph_uid") or ""))
        return {"node_uid": node_uid, "online": bool(g), "source": "local"}
    try:
        import httpx
        from core import config as _cfg
        for peer in (_cfg.HIVE_PEERS or []):
            try:
                r = httpx.get(peer.rstrip("/") + "/node-workspace/public-content/" + node_uid, timeout=3, trust_env=False)
                if r.status_code == 200:
                    return {"node_uid": node_uid, "online": True, "source": peer}
            except Exception:
                continue
    except Exception:
        pass
    return {"node_uid": node_uid, "online": False, "source": "remote"}


def invoke_remote(node_uid: str, caller_sases_id: str, params: dict | None = None) -> dict:
    from core import wisdom_directory_client
    result = wisdom_directory_client.invoke(node_uid, caller_sases_id, params or {})
    if not result:
        raise ValueError("remote invocation unavailable")
    return result


def invocation_status(invocation_id: str) -> dict:
    from core import wisdom_directory_client
    result = wisdom_directory_client.get_invocation(invocation_id)
    if not result:
        raise KeyError("invocation not found")
    return result


PREVIEW_TEXT_LIMIT = 200000
PREVIEW_TEXT_EXTS = (".txt", ".md", ".json", ".csv")
PREVIEW_OFFICE_EXTS = (".docx", ".pptx", ".xlsx")


def _preview_docx(path: Path) -> str:
    from docx import Document
    doc = Document(str(path))
    parts: list[str] = []
    for para in doc.paragraphs:
        parts.append(para.text)
    for table in doc.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _preview_pptx(path: Path) -> str:
    from pptx import Presentation
    prs = Presentation(str(path))
    parts: list[str] = []
    for idx, slide in enumerate(prs.slides, 1):
        parts.append("--- slide %d ---" % idx)
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _preview_xlsx(path: Path) -> str:
    from openpyxl import load_workbook
    wb = load_workbook(str(path), read_only=True, data_only=True)
    parts: list[str] = []
    try:
        for ws in wb.worksheets:
            parts.append("--- sheet %s ---" % ws.title)
            for row in ws.iter_rows(values_only=True):
                parts.append("\t".join("" if c is None else str(c) for c in row))
    finally:
        try:
            wb.close()
        except Exception:
            pass
    return "\n".join(parts)


def preview_media(reader_sases_id: str, node_uid: str, media_id: str) -> dict:
    """Extract plain text preview of a published media item.

    Token verification is done by the route (verify_media_token); this function
    only enforces owner/visibility/entitlement via resolve_media.
    """
    path, _mime = resolve_media(node_uid, media_id, reader_sases_id)
    ext = path.suffix.lower()
    if ext in PREVIEW_TEXT_EXTS:
        text = path.read_text(encoding="utf-8", errors="replace")
    elif ext == ".docx":
        text = _preview_docx(path)
    elif ext == ".pptx":
        text = _preview_pptx(path)
    elif ext == ".xlsx":
        text = _preview_xlsx(path)
    else:
        raise ValueError("unsupported preview format: %s" % (ext or "unknown"))
    truncated = len(text) > PREVIEW_TEXT_LIMIT
    if truncated:
        text = text[:PREVIEW_TEXT_LIMIT]
    return {"ok": True, "kind": "text", "format": ext.lstrip("."), "text": text, "truncated": truncated}
