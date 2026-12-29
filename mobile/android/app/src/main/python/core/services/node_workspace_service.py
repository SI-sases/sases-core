"""Local-first node workspace. User content stays on the user's machine."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

from jose import JWTError, jwt

SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def root() -> Path:
    configured = (os.environ.get("SASES_NODE_WORKSPACE") or "").strip()
    base = Path(configured) if configured else (Path("data") / "node_workspace")
    return base.resolve()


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


MEDIA_KINDS = {
    "video": (".mp4", ".webm", ".mov", ".m4v", ".mkv", ".avi"),
    "audio": (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"),
    "image": (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".svg"),
    "model": (".stl", ".glb", ".gltf", ".obj"),
    "cad": (".step", ".stp", ".iges", ".igs", ".dxf", ".dwg", ".brep"),
    "game": (".pck", ".uproject", ".unity", ".tscn", ".scn", ".prefab"),
    "eda": (".gds", ".gdsii", ".oas", ".lef", ".def", ".sdc", ".spef", ".v", ".sv", ".vh", ".vhd", ".vcd", ".asc", ".pcf", ".bin"),
    "document": (".pdf", ".txt", ".md", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf"),
    "code": (".json", ".yaml", ".yml", ".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".htm", ".css", ".xml", ".csv"),
    "midi": (".mid", ".midi"),
    "archive": (".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".sasespack"),
}
MEDIA_MIME = {"video": "video/mp4", "audio": "audio/mpeg", "image": "image/jpeg", "model": "model/stl",
               "cad": "application/octet-stream", "game": "application/octet-stream",
               "eda": "application/octet-stream", "document": "application/octet-stream",
               "code": "text/plain", "midi": "audio/midi", "archive": "application/zip"}
MEDIA_MIME_BY_EXT = {
    ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
    ".m4v": "video/x-m4v", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
    ".aac": "audio/aac", ".ogg": "audio/ogg", ".flac": "audio/flac",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp", ".svg": "image/svg+xml",
    ".stl": "model/stl", ".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".obj": "model/obj",
    ".step": "model/step", ".stp": "model/step", ".iges": "model/iges", ".igs": "model/iges",
    ".dxf": "image/vnd.dxf", ".dwg": "image/vnd.dwg", ".brep": "application/octet-stream",
    ".pck": "application/octet-stream", ".uproject": "application/json", ".unity": "text/plain",
    ".tscn": "text/plain", ".scn": "text/plain", ".prefab": "text/plain",
    ".gds": "application/octet-stream", ".gdsii": "application/octet-stream",
    ".oas": "application/octet-stream", ".lef": "text/plain", ".def": "text/plain",
    ".sdc": "text/plain", ".spef": "text/plain", ".asc": "text/plain", ".pcf": "text/plain",
    ".bin": "application/octet-stream", ".v": "text/x-verilog",
    ".sv": "text/x-systemverilog", ".vh": "text/x-verilog", ".vhd": "text/x-vhdl",
    ".vcd": "text/plain", ".pdf": "application/pdf",
    ".doc": "application/msword", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint", ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain", ".md": "text/markdown", ".rtf": "application/rtf",
    ".json": "application/json", ".yaml": "application/yaml", ".yml": "application/yaml",
    ".py": "text/x-python", ".js": "text/javascript", ".jsx": "text/javascript",
    ".ts": "text/typescript", ".tsx": "text/typescript", ".html": "text/html", ".htm": "text/html",
    ".css": "text/css", ".xml": "application/xml", ".csv": "text/csv",
    ".mid": "audio/midi", ".midi": "audio/midi",
    ".zip": "application/zip", ".rar": "application/vnd.rar", ".7z": "application/x-7z-compressed",
    ".tar": "application/x-tar", ".gz": "application/gzip", ".tgz": "application/gzip",
    ".sasespack": "application/zip",
}


def _media_mime(path: Path, kind: str) -> str:
    return MEDIA_MIME_BY_EXT.get(str(path.suffix).lower()) or MEDIA_MIME.get(kind, "application/octet-stream")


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
    ext = Path(str(path or "")).suffix.lower()
    for kind, exts in MEDIA_KINDS.items():
        if ext in exts:
            return kind
    return ""


def _collect_media(results, limit: int = 24) -> list[dict]:
    """Collect media files produced by a run's results (video/audio/image)."""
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
                      "mime": _media_mime(fp, kind), "name": fp.name})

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
    output_results = [r for r in results if isinstance(r, dict)
                      and r.get("type") == "si.output" and r.get("ok") is not False]
    if output_results:
        media = _collect_media(output_results)
        if media:
            return media
    export_types = {"si.image.export", "si.3d.export", "si.3d.render",
                    "si.media.video.export", "si.music.render", "si.music.midi.export",
                    "si.capability.run"}
    export_results = [r for r in results if isinstance(r, dict)
                      and r.get("type") in export_types and r.get("ok") is not False]
    if export_results:
        media = _collect_media(export_results)
        if media:
            return media
    return _collect_media(results)


def _content_block(media: list[dict], node_uid: str = "") -> dict:
    """Content metadata for a published manifest (extensible to image/audio)."""
    from core.services import artifact_kind_service
    items = []
    for idx, m in enumerate(media):
        mid = "m%d" % idx
        items.append({"id": mid, "kind": m["kind"], "mime": m["mime"],
                      "name": m["name"], "size": m["size"],
                      "url": MEDIA_URL_PREFIX + node_uid + "/" + mid})
    primary = next((it for it in items if it["kind"] not in ("code", "text")),
                   items[0] if items else None)
    if primary is None:
        return {"type": "none", "items": items, "primary": "",
                "presentation": "none", "runtime": "none"}
    return {"type": primary["kind"], "items": items, "primary": primary["id"],
            "presentation": artifact_kind_service.presentation_for(primary["kind"]),
            "runtime": artifact_kind_service.runtime_for(primary["kind"])}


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
        return {"ok": True, "node_uid": node_uid, "review_status": "rejected"}
    raise ValueError("invalid review action")


def publish_graph(sases_id: str, graph_uid: str, graph: dict, name: str = "", version: int = 1, visibility: str = "public", allowed_callers: list[str] | None = None, node_kind: str = "user", stake_credits: float = 0.0, price: float = 0.0) -> dict:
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
    }
    if allowed_callers:
        manifest["allowed_callers"] = [str(item) for item in allowed_callers if str(item).strip()]
    media = latest_run_media(sases_id, graph_uid)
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
            "content": manifest.get("content") or {"type": "none", "items": [], "primary": ""},
            "manifest": manifest}


def list_manifests(sases_id: str) -> list[dict]:
    from core.services import node_asset_store
    rows = [a for a in node_asset_store.list_for(sases_id) if a.get("published") and a.get("owner_sases_id") == sases_id]
    return [_asset_row(a) for a in rows]


def recommend(sases_id: str, limit: int = 20) -> list[dict]:
    from core.services import node_asset_store
    rows = node_asset_store.list_published()
    import random
    random.shuffle(rows)
    result = [_asset_row(a) for a in rows[:int(limit)]]
    try:
        from core import wisdom_directory_client
        for item in wisdom_directory_client.fetch_directory(limit):
            if not isinstance(item, dict):
                continue
            node_uid = str(item.get("node_uid") or "")
            if not node_uid or any(x.get("node_uid") == node_uid for x in result):
                continue
            manifest = item.get("manifest") if isinstance(item.get("manifest"), dict) else {}
            result.append({
                "node_uid": node_uid, "owner_sases_id": item.get("owner_sases_id", ""),
                "graph_uid": item.get("graph_uid", ""), "title": item.get("title", node_uid),
                "node_type": item.get("node_type", "user"), "version": int(item.get("version") or 1),
                "content_hash": item.get("content_hash", ""), "availability": "remote",
                "visibility": item.get("visibility", "public"), "published_at": item.get("updated_at", ""),
                "updated_at": item.get("updated_at", ""), "online": bool(item.get("online")),
                "manifest": manifest,
            })
            if len(result) >= int(limit):
                break
    except Exception:
        pass
    return result[:int(limit)]


def get_manifest(node_uid: str) -> dict | None:
    from core.services import node_asset_store
    asset = node_asset_store.get(node_uid)
    if not asset or not asset.get("published"):
        return None
    return _asset_row(asset)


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
        content = _signed_content(_content_block(_load_media_registry(owner, graph_uid), str(m.get("node_uid") or "")), reader_sases_id, str(m.get("node_uid") or ""))
        return {"manifest": m, "content": content, "graph": snapshot}
    from core.services import node_graph_service
    g = node_graph_service.get_graph(owner, graph_uid)
    if g:
        content = _signed_content(_content_block(_load_media_registry(owner, graph_uid), str(m.get("node_uid") or "")), reader_sases_id, str(m.get("node_uid") or ""))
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
    content = _signed_content(_content_block(_load_media_registry(owner, graph_uid), str(m.get("node_uid") or "")), "", str(m.get("node_uid") or ""))
    snapshot = _published_snapshot(owner, graph_uid, int(m.get("version") or 1))
    if snapshot:
        return {"manifest": m, "content": content, "graph": snapshot}
    from core.services import node_graph_service
    g = node_graph_service.get_graph(owner, graph_uid)
    if not g:
        raise KeyError("content unavailable")
    return {"manifest": m, "content": content, "graph": g}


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
