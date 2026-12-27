"""Typed capability registry and local worker execution.

This is the first slice of the capability/worker protocol: manifests declare
inputs/outputs, local builtin workers execute, and jobs/artifacts reuse the
shared node_jobs/node_artifacts tables.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
import threading
import time
import uuid
from pathlib import Path

from core.db import db_cursor
from core.services import artifact_kind_service, node_job_service, upload_service

PROTOCOL = "sases.capability/v1"
WORKERS_FILE = Path(os.environ.get("SASES_CAPABILITY_WORKERS_FILE") or (Path("data") / "capability_workers.json"))
ARTIFACTS_DIR = Path(os.environ.get("SASES_CAPABILITY_ARTIFACTS") or "data/artifacts")
WORKSPACE_DIR = Path(os.environ.get("SASES_CAPABILITY_WORKSPACE") or "data/node_workspace")
ASSETS_DIR = Path(os.environ.get("SASES_CAPABILITY_ASSETS") or "")
MAX_ACTIVE_JOBS_PER_USER = 4
MAX_INLINE_BYTES = 25 * 1024 * 1024
MAX_STREAM_BYTES = 1024 * 1024 * 1024
DEFAULT_RESOURCES = {"cpu": 1, "memory_mb": 256, "disk_mb": 512, "gpu": 0}
USER_RESOURCE_LIMITS = {"cpu": 4, "memory_mb": 4096, "disk_mb": 8192, "gpu": 1}
RECEIPT_MAX_AGE = 300

CAPABILITIES = [
    {
        "id": "sases.artifact.inspect",
        "title": "文件体检",
        "domain": "artifact",
        "description": "读取文件类型、MIME、大小、SHA256 和图片尺寸，生成 JSON 报告。",
        "protocol": PROTOCOL,
        "runtime": "builtin",
        "worker": "artifact_inspect",
        "risk": "read",
        "approval_required": False,
        "long_running": False,
        "inputs": [
            {"name": "file", "type": "file", "required": True, "description": "上传或节点产物文件"},
        ],
        "outputs": [
            {"name": "report", "type": "document", "format": "json", "viewer": "text"},
        ],
        "params": [],
        "resources": {"cpu": 1, "memory_mb": 128, "disk_mb": 64, "gpu": 0},
        "version": 1,
    },
]


def _external_capabilities() -> list[dict]:
    path = WORKERS_FILE
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    workers = data if isinstance(data, list) else (data.get("workers") if isinstance(data, dict) else [])
    if not isinstance(workers, list):
        return []
    out = []
    for worker in workers:
        if not isinstance(worker, dict):
            continue
        endpoint = str(worker.get("endpoint") or "").strip().rstrip("/")
        if not endpoint.startswith(("http://", "https://")):
            continue
        for cap in worker.get("capabilities") or []:
            if not isinstance(cap, dict) or not cap.get("id"):
                continue
            item = dict(cap)
            item["protocol"] = str(item.get("protocol") or PROTOCOL)
            item["runtime"] = "http"
            item["endpoint"] = endpoint
            item["worker_id"] = str(worker.get("id") or item.get("worker") or "")
            item["worker"] = str(item.get("worker") or item["worker_id"])
            item["timeout"] = int(item.get("timeout") or worker.get("timeout") or 60)
            item.setdefault("risk", "read")
            item.setdefault("inputs", [])
            item.setdefault("outputs", [])
            item.setdefault("params", [])
            item.setdefault("resources", dict(DEFAULT_RESOURCES))
            transport = str(worker.get("input_transport") or item.get("input_transport") or "path")
            item["input_transport"] = transport if transport in ("path", "upload") else "path"
            token_env = str(worker.get("auth_token_env") or item.get("auth_token_env") or "").strip()
            if token_env:
                token = os.environ.get(token_env, "")
                if not token:
                    continue
                item["_auth_token"] = token
            keys = []
            for raw_key in list(worker.get("public_keys") or item.get("public_keys") or []):
                if str(raw_key or "").strip():
                    keys.append(str(raw_key).strip())
            pub_env = str(worker.get("public_key_env") or item.get("public_key_env") or "").strip()
            pub = str(worker.get("public_key") or item.get("public_key") or "").strip()
            if pub_env:
                env_key = os.environ.get(pub_env, "").strip()
                if not env_key:
                    continue
                pub = env_key
            if pub:
                keys.append(pub)
            if keys:
                keys = list(dict.fromkeys(keys))
                item["_public_keys"] = keys
                item["_public_key"] = keys[0]
            out.append(item)
    return out


def _all_capabilities() -> list[dict]:
    out, seen = [], set()
    for item in list(CAPABILITIES) + _external_capabilities():
        cid = str(item.get("id") or "")
        if not cid or cid in seen:
            continue
        seen.add(cid)
        out.append(dict(item))
    return out


def list_capabilities() -> list[dict]:
    return [{k: v for k, v in item.items() if not str(k).startswith("_")}
            for item in _all_capabilities()]


def get_capability(capability_id: str) -> dict | None:
    for item in _all_capabilities():
        if item["id"] == str(capability_id or ""):
            return item
    return None


def _worker_headers(cap: dict) -> dict:
    token = str(cap.get("_auth_token") or "")
    return {"Authorization": "Bearer " + token} if token else {}


def _verified_worker_json(cap: dict, response, expected_nonce: str = "") -> dict:
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("worker returned invalid JSON")
    keys = cap.get("_public_keys") or ([cap.get("_public_key")] if cap.get("_public_key") else [])
    if not keys:
        return data
    signature = str(data.get("signature") or "")
    payload = data.get("payload")
    if payload is None:
        payload = {k: v for k, v in data.items() if k != "signature"}
    if not isinstance(payload, dict) or not signature:
        raise ValueError("worker response missing signature")
    from core.node import identity
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if not any(identity.verify(str(k), signature, raw) for k in keys):
        raise ValueError("invalid worker response signature")
    if expected_nonce:
        if str(payload.get("nonce") or "") != str(expected_nonce):
            raise ValueError("worker response nonce mismatch")
        try:
            issued_at = float(payload.get("issued_at"))
        except Exception:
            raise ValueError("worker response timestamp missing")
        if abs(time.time() - issued_at) > RECEIPT_MAX_AGE:
            raise ValueError("worker response expired")
    return payload


def _worker_artifact_url(cap: dict, raw: str) -> str:
    from urllib.parse import urljoin, urlparse
    base = str(cap.get("endpoint") or "").rstrip("/") + "/"
    endpoint = urlparse(base)
    target = urljoin(base, str(raw or ""))
    parsed = urlparse(target)
    if parsed.scheme not in ("http", "https") or parsed.netloc != endpoint.netloc:
        raise ValueError("worker artifact URL must be same-origin")
    return target


def _upload_http_inputs(cap: dict, inputs: list, job_id: str, nonce: str) -> list[dict]:
    import httpx
    from urllib.parse import quote
    endpoint = str(cap.get("endpoint") or "").rstrip("/") + "/inputs"
    timeout = max(2, min(3600, int(cap.get("timeout") or 60)))
    out = []
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        for item in inputs:
            p = _input_path(item)
            headers = _worker_headers(cap)
            headers.update({
                "Content-Type": "application/octet-stream",
                "Content-Length": str(p.stat().st_size),
                "X-SASES-Nonce": nonce,
                "X-SASES-Job-Id": job_id,
                "X-SASES-Capability-Id": str(cap.get("id") or ""),
                "X-SASES-Issued-At": str(time.time()),
                "X-SASES-Filename": quote(p.name),
            })
            with p.open("rb") as f:
                r = client.post(endpoint, content=f, headers=headers)
            if r.status_code >= 400:
                raise ValueError("worker input upload HTTP " + str(r.status_code) + ": " + (r.text or "")[:300])
            data = _verified_worker_json(cap, r, nonce)
            if not isinstance(data, dict) or not data.get("ok"):
                raise ValueError(str((data or {}).get("error") or "worker input upload failed")[:300])
            input_id = str(data.get("input_id") or "")
            if not input_id:
                raise ValueError("worker input upload missing input_id")
            out.append({"input_id": input_id, "name": p.name,
                        "artifact_id": str(item.get("artifact_id") or "") if isinstance(item, dict) else ""})
    return out


def _save_http_artifacts(cap: dict, artifacts: list, user_id: int,
                         graph_uid: str, node_id: str, job_id: str = "") -> list[dict]:
    import httpx
    out_dir = ARTIFACTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    total_stream = 0
    for art in artifacts or []:
        if not isinstance(art, dict):
            continue
        name = os.path.basename(str(art.get("name") or "artifact.bin")) or "artifact.bin"
        target = out_dir / ("cap_" + uuid.uuid4().hex[:12] + "_" + name)
        encoded = str(art.get("content_base64") or "")
        url = str(art.get("url") or "")
        if encoded:
            try:
                raw = base64.b64decode(encoded, validate=True)
            except Exception:
                raise ValueError("worker artifact is not valid base64")
            if len(raw) > MAX_INLINE_BYTES:
                raise ValueError("worker inline artifact exceeds limit")
            target.write_bytes(raw)
            if job_id:
                node_job_service.update_job(job_id, progress=95)
        elif url:
            full_url = _worker_artifact_url(cap, url)
            tmp = target.with_suffix(target.suffix + ".part")
            try:
                with httpx.Client(timeout=max(2, min(3600, int(cap.get("timeout") or 60))),
                                  trust_env=False) as client:
                    with client.stream("GET", full_url, headers=_worker_headers(cap),
                                       follow_redirects=False) as resp:
                        if resp.status_code != 200:
                            raise ValueError("worker artifact HTTP " + str(resp.status_code))
                        total = int(resp.headers.get("content-length") or 0)
                        current = (node_job_service.get_job(job_id) or {}).get("progress") if job_id else 0
                        base = min(94, max(40, int(current or 0)))
                        span = 95 - base
                        received = 0
                        last_progress = None
                        with tmp.open("wb") as f:
                            for chunk in resp.iter_bytes(64 * 1024):
                                total_stream += len(chunk)
                                received += len(chunk)
                                if total_stream > MAX_STREAM_BYTES:
                                    raise ValueError("worker streamed artifact exceeds limit")
                                f.write(chunk)
                                if job_id and total > 0 and span > 0:
                                    p = base + int(span * min(1.0, received / total))
                                    if p != last_progress:
                                        node_job_service.update_job(job_id, progress=p)
                                        last_progress = p
                tmp.replace(target)
                if job_id:
                    node_job_service.update_job(job_id, progress=95)
            except Exception:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
                raise
        else:
            continue
        kind = str(art.get("kind") or artifact_kind_service.kind_for(str(target)) or "file")
        fmt = str(art.get("format") or target.suffix.lstrip(".") or "bin")
        saved.append(node_job_service.register_file(str(target), graph_uid, node_id, user_id, kind, fmt))
    return saved


def _roots() -> list[Path]:
    roots = [Path(upload_service.UPLOAD_DIR), ARTIFACTS_DIR, WORKSPACE_DIR]
    if str(ASSETS_DIR) and str(ASSETS_DIR) != ".":
        roots.append(ASSETS_DIR)
    out = []
    for root in roots:
        try:
            out.append(root.resolve())
        except Exception:
            pass
    return out


def _allowed_path(path: Path) -> bool:
    try:
        resolved = path.resolve()
    except Exception:
        return False
    for root in _roots():
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _input_path(item) -> Path:
    if isinstance(item, str):
        item = {"path": item}
    if not isinstance(item, dict):
        raise ValueError("invalid capability input")
    raw = str(item.get("path") or "").strip()
    artifact_id = str(item.get("artifact_id") or "").strip()
    if artifact_id:
        art = node_job_service.get_artifact(artifact_id)
        if not art:
            raise ValueError("artifact not found")
        if not art.get("path"):
            raise ValueError("artifact has no file")
        raw = str(art["path"])
    if not raw:
        raise ValueError("capability input file required")
    if raw.startswith("/uploads/"):
        raw = str(Path(upload_service.UPLOAD_DIR) / os.path.basename(raw))
    elif raw.startswith("/artifacts/"):
        raw = str(ARTIFACTS_DIR / os.path.basename(raw))
    path = Path(raw)
    if not path.is_absolute():
        path = (Path.cwd() / path)
    path = path.resolve()
    if not _allowed_path(path):
        raise PermissionError("input path is outside allowed capability roots")
    if not path.is_file():
        raise FileNotFoundError("capability input missing")
    return path


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _artifact_inspect(inputs, params, job_id: str) -> dict:
    if not inputs:
        raise ValueError("file inspect requires an input")
    path = _input_path(inputs[0])
    kind = artifact_kind_service.kind_for(str(path)) or "file"
    report = {
        "ok": True,
        "input": {
            "name": path.name,
            "extension": path.suffix.lower(),
            "kind": kind,
            "mime": artifact_kind_service.mime_for(str(path), kind),
            "size": path.stat().st_size,
            "sha256": _sha256(path),
        },
    }
    if kind == "image":
        try:
            from PIL import Image
            with Image.open(path) as im:
                report["input"]["width"] = im.width
                report["input"]["height"] = im.height
                report["input"]["image_mode"] = im.mode
        except Exception as exc:
            report["input"]["image_error"] = str(exc)[:200]
    out_dir = ARTIFACTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / ("cap_" + uuid.uuid4().hex[:16] + ".json")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"report": report, "output": str(out), "format": "json", "kind": "code"}


_BUILTIN_WORKERS = {
    "artifact_inspect": _artifact_inspect,
}


def _http_worker_async(cap: dict, inputs: list, params: dict, job_id: str,
                       user_id: int, graph_uid: str, node_id: str,
                       worker_job_id: str = "", nonce: str = "") -> dict:
    import httpx
    endpoint = str(cap.get("endpoint") or "").rstrip("/")
    timeout = max(2, min(3600, int(cap.get("timeout") or 60)))
    headers = _worker_headers(cap)
    if nonce:
        headers["X-SASES-Nonce"] = nonce
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        if not worker_job_id:
            if cap.get("input_transport") == "upload":
                resolved = _upload_http_inputs(cap, inputs, job_id, nonce)
            else:
                resolved = []
                for item in inputs:
                    p = _input_path(item)
                    resolved.append({"path": str(p), "name": p.name,
                                     "artifact_id": str(item.get("artifact_id") or "") if isinstance(item, dict) else ""})
            payload = {"protocol": PROTOCOL, "job_id": job_id, "capability_id": cap["id"],
                       "inputs": resolved, "params": params or {},
                       "nonce": nonce, "issued_at": time.time()}
            r = client.post(endpoint + "/jobs", json=payload, headers=headers)
            if r.status_code >= 400:
                raise ValueError("worker submit HTTP " + str(r.status_code) + ": " + (r.text or "")[:300])
            data = _verified_worker_json(cap, r, nonce)
            worker_job_id = str(data.get("worker_job_id") or data.get("id") or "")
            if not worker_job_id:
                raise ValueError("worker did not return worker_job_id")
            node_job_service.update_job(job_id, external_ref=worker_job_id, progress=8)
        else:
            node_job_service.update_job(job_id, progress=8)
        deadline = time.time() + timeout
        while time.time() < deadline:
            current = node_job_service.get_job(job_id) or {}
            if str(current.get("status") or "") == "cancelled":
                try:
                    client.post(endpoint + "/jobs/" + worker_job_id + "/cancel",
                                headers=headers, timeout=10)
                except Exception:
                    pass
                return {"cancelled": True}
            s = client.get(endpoint + "/jobs/" + worker_job_id, headers=headers)
            if s.status_code >= 400:
                raise ValueError("worker poll HTTP " + str(s.status_code))
            st = _verified_worker_json(cap, s, nonce)
            status = str(st.get("status") or "").lower()
            if st.get("progress") is not None:
                node_job_service.update_job(job_id, progress=min(90, int(st.get("progress") or 0)))
            if status in ("cancelled", "canceled"):
                return {"cancelled": True}
            if status in ("failed", "error"):
                raise ValueError(str(st.get("error") or "worker failed")[:500])
            if status in ("succeeded", "completed", "done") and st.get("ok", True):
                artifacts = _save_http_artifacts(cap, st.get("artifacts") or [],
                                                 user_id, graph_uid, node_id, job_id)
                primary = artifacts[0] if artifacts else None
                return {"result": st.get("result") or {}, "artifacts": artifacts,
                        "artifact": primary, "output": str(primary.get("path") or "") if primary else "",
                        "format": str(primary.get("format") or "") if primary else "",
                        "kind": str(primary.get("kind") or "") if primary else ""}
            time.sleep(0.5)
        try:
            client.post(endpoint + "/jobs/" + worker_job_id + "/cancel",
                        headers=headers, timeout=10)
        except Exception:
            pass
        raise TimeoutError("worker job timeout")


def _http_worker(cap: dict, inputs: list, params: dict, job_id: str,
                 user_id: int, graph_uid: str, node_id: str, nonce: str = "") -> dict:
    import httpx
    if cap.get("async"):
        return _http_worker_async(cap, inputs, params, job_id, user_id, graph_uid, node_id,
                                  nonce=nonce)
    if cap.get("input_transport") == "upload":
        resolved = _upload_http_inputs(cap, inputs, job_id, nonce)
    else:
        resolved = []
        for item in inputs:
            p = _input_path(item)
            resolved.append({"path": str(p), "name": p.name,
                             "artifact_id": str(item.get("artifact_id") or "") if isinstance(item, dict) else ""})
    payload = {"protocol": PROTOCOL, "job_id": job_id, "capability_id": cap["id"],
               "inputs": resolved, "params": params or {},
               "nonce": nonce, "issued_at": time.time()}
    endpoint = str(cap.get("endpoint") or "").rstrip("/") + "/run"
    timeout = max(1, min(3600, int(cap.get("timeout") or 60)))
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        r = client.post(endpoint, json=payload, headers=_worker_headers(cap))
    if r.status_code >= 400:
        raise ValueError("worker HTTP " + str(r.status_code) + ": " + (r.text or "")[:300])
    data = _verified_worker_json(cap, r, nonce)
    if not isinstance(data, dict) or not data.get("ok"):
        raise ValueError(str((data or {}).get("error") or "worker failed")[:500])
    artifacts = _save_http_artifacts(cap, data.get("artifacts") or [],
                                     user_id, graph_uid, node_id, job_id)
    primary = artifacts[0] if artifacts else None
    return {"result": data.get("result") or {}, "artifacts": artifacts,
            "artifact": primary, "output": str(primary.get("path") or "") if primary else "",
            "format": str(primary.get("format") or "") if primary else "",
            "kind": str(primary.get("kind") or "") if primary else ""}


def _active_job_count(user_id: int) -> int:
    node_job_service.ensure_schema()
    with db_cursor() as cur:
        row = cur.execute(
            "SELECT COUNT(*) AS n FROM node_jobs WHERE user_id=? AND status IN ('queued','running','waiting_external')",
            (int(user_id),)).fetchone()
    return int(row["n"] if row else 0)


def _resource_demand(cap: dict) -> dict:
    declared = cap.get("resources") if isinstance(cap.get("resources"), dict) else {}
    demand = {}
    for key, default in DEFAULT_RESOURCES.items():
        try:
            demand[key] = max(0.0, float(declared.get(key, default)))
        except Exception:
            demand[key] = float(default)
    return demand


def _active_resources(user_id: int) -> dict:
    node_job_service.ensure_schema()
    usage = {key: 0.0 for key in DEFAULT_RESOURCES}
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT resources_json FROM node_jobs WHERE user_id=? "
            "AND status IN ('queued','running','waiting_external')",
            (int(user_id),)).fetchall()
    for row in rows:
        try:
            data = json.loads(row["resources_json"] or "{}")
        except Exception:
            data = {}
        if not isinstance(data, dict):
            continue
        for key in usage:
            try:
                usage[key] += max(0.0, float(data.get(key, 0) or 0))
            except Exception:
                pass
    return usage


def _check_resource_quota(user_id: int, cap: dict) -> None:
    demand = _resource_demand(cap)
    usage = _active_resources(user_id)
    for key, limit in USER_RESOURCE_LIMITS.items():
        if usage.get(key, 0.0) + demand.get(key, 0.0) > float(limit):
            raise ValueError("capability resource quota exceeded: " + key)


def run_capability(user_id: int, capability_id: str, inputs: list | None = None,
                   params: dict | None = None, graph_uid: str = "", node_id: str = "",
                   job_id: str = "") -> dict:
    cap = get_capability(capability_id)
    if not cap:
        raise KeyError("capability not found: " + str(capability_id))
    runtime = str(cap.get("runtime") or "")
    worker = None
    if runtime == "builtin":
        worker = _BUILTIN_WORKERS.get(str(cap.get("worker") or ""))
        if not worker:
            raise ValueError("worker not registered: " + str(cap.get("worker")))
    elif runtime == "http":
        if not str(cap.get("endpoint") or "").strip():
            raise ValueError("HTTP capability endpoint missing")
    else:
        raise ValueError("unsupported capability runtime: " + runtime)
    if cap.get("risk") not in ("read", "write", "high"):
        raise ValueError("invalid capability risk")
    if cap.get("risk") != "read":
        raise PermissionError("capability approval workflow required")
    inputs = inputs or []
    params = params or {}
    nonce = ""
    if job_id:
        existing = node_job_service.get_job(job_id)
        if not existing:
            raise KeyError("job not found: " + str(job_id))
        if str(existing.get("status") or "") in ("succeeded", "failed", "cancelled"):
            return {"ok": False, "job_id": job_id, "capability_id": capability_id,
                    "error": "job already terminal"}
        if int(existing.get("user_id") or 0) != int(user_id):
            raise PermissionError("job owner mismatch")
        nonce = str(existing.get("request_nonce") or "")
        if not nonce:
            nonce = secrets.token_urlsafe(18)
            node_job_service.set_job_nonce(job_id, nonce)
    else:
        if _active_job_count(user_id) >= MAX_ACTIVE_JOBS_PER_USER:
            raise ValueError("capability quota exceeded: active job limit")
        _check_resource_quota(user_id, cap)
        nonce = secrets.token_urlsafe(18)
        job = node_job_service.create_job(graph_uid, node_id, capability_id, user_id,
                                          inputs=inputs, params=params,
                                          resources=_resource_demand(cap), nonce=nonce)
        job_id = job["job_id"]
    node_job_service.update_job(job_id, status="running", progress=5)
    try:
        if runtime == "builtin":
            out = worker(inputs, params, job_id)
            artifact = None
            artifacts = []
            if out.get("output"):
                artifact = node_job_service.register_file(
                    out["output"], graph_uid, node_id, user_id,
                    out.get("kind") or "code", out.get("format") or "json")
                artifacts = [artifact]
            out["artifact"] = artifact
            out["artifacts"] = artifacts
            out["output"] = str(artifact.get("path") or out.get("output") or "") if artifact else out.get("output") or ""
        else:
            out = _http_worker(cap, inputs, params, job_id, user_id, graph_uid, node_id,
                               nonce=nonce)
            if "report" not in out:
                out["report"] = out.get("result") or {}
        if out.get("cancelled") or str((node_job_service.get_job(job_id) or {}).get("status") or "") == "cancelled":
            node_job_service.update_job(job_id, status="cancelled", error="cancelled")
            return {"ok": False, "job_id": job_id, "capability_id": capability_id, "error": "cancelled"}
        node_job_service.update_job(job_id, status="succeeded", progress=100)
        return {"ok": True, "job_id": job_id, "capability_id": capability_id, **out}
    except Exception as exc:
        node_job_service.update_job(job_id, status="failed", progress=100, error=str(exc))
        return {"ok": False, "job_id": job_id, "capability_id": capability_id, "error": str(exc)[:500]}


def submit_capability(user_id: int, capability_id: str, inputs: list | None = None,
                      params: dict | None = None, graph_uid: str = "", node_id: str = "") -> dict:
    cap = get_capability(capability_id)
    if not cap:
        raise KeyError("capability not found: " + str(capability_id))
    if cap.get("risk") != "read":
        raise PermissionError("capability approval workflow required")
    runtime = str(cap.get("runtime") or "")
    if runtime == "builtin":
        if not _BUILTIN_WORKERS.get(str(cap.get("worker") or "")):
            raise ValueError("worker not registered: " + str(cap.get("worker")))
    elif runtime == "http":
        if not str(cap.get("endpoint") or "").strip():
            raise ValueError("HTTP capability endpoint missing")
    else:
        raise ValueError("unsupported capability runtime: " + runtime)
    if _active_job_count(user_id) >= MAX_ACTIVE_JOBS_PER_USER:
        raise ValueError("capability quota exceeded: active job limit")
    _check_resource_quota(user_id, cap)
    nonce = secrets.token_urlsafe(18)
    return node_job_service.create_job(graph_uid, node_id, capability_id, user_id,
                                       inputs=inputs or [], params=params or {},
                                       resources=_resource_demand(cap), nonce=nonce)


def execute_submitted_job(job_id: str) -> dict:
    job = node_job_service.get_job(job_id)
    if not job:
        return {"ok": False, "job_id": job_id, "error": "job not found"}
    try:
        inputs = json.loads(job.get("inputs_json") or "[]")
    except Exception:
        inputs = []
    try:
        params = json.loads(job.get("params_json") or "{}")
    except Exception:
        params = {}
    try:
        return run_capability(int(job.get("user_id") or 0), str(job.get("capability") or ""),
                              inputs, params, str(job.get("graph_uid") or ""),
                              str(job.get("node_id") or ""), job_id=job_id)
    except Exception as exc:
        node_job_service.update_job(job_id, status="failed", progress=100, error=str(exc))
        return {"ok": False, "job_id": job_id, "error": str(exc)[:500]}


def resume_submitted_job(job_id: str) -> dict:
    job = node_job_service.get_job(job_id)
    if not job:
        return {"ok": False, "job_id": job_id, "error": "job not found"}
    cap = get_capability(str(job.get("capability") or ""))
    if not cap or cap.get("runtime") != "http" or not cap.get("async") or not str(job.get("external_ref") or ""):
        node_job_service.update_job(job_id, status="failed", progress=100,
                                    error="interrupted by server restart; cannot resume")
        return {"ok": False, "job_id": job_id, "error": "cannot resume"}
    nonce = str(job.get("request_nonce") or "")
    if not nonce:
        nonce = secrets.token_urlsafe(18)
        node_job_service.set_job_nonce(job_id, nonce)
    try:
        out = _http_worker_async(cap, [], {}, job_id, int(job.get("user_id") or 0),
                                 str(job.get("graph_uid") or ""), str(job.get("node_id") or ""),
                                 worker_job_id=str(job.get("external_ref") or ""), nonce=nonce)
        if out.get("cancelled") or str((node_job_service.get_job(job_id) or {}).get("status") or "") == "cancelled":
            node_job_service.update_job(job_id, status="cancelled", error="cancelled")
            return {"ok": False, "job_id": job_id, "error": "cancelled"}
        node_job_service.update_job(job_id, status="succeeded", progress=100)
        return {"ok": True, "job_id": job_id, **out}
    except Exception as exc:
        node_job_service.update_job(job_id, status="failed", progress=100, error=str(exc))
        return {"ok": False, "job_id": job_id, "error": str(exc)[:500]}


def recover_capability_jobs_sync() -> dict:
    """Mobile/ThreadingHTTPServer recovery: spawn worker threads from a sync loop."""
    node_job_service.ensure_schema()
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT job_id, capability, status, external_ref FROM node_jobs "
            "WHERE status IN ('queued','running','waiting_external')"
        ).fetchall()
    scheduled, failed = 0, 0
    for row in rows:
        job_id = str(row["job_id"])
        cap = get_capability(str(row["capability"] or ""))
        if not cap:
            continue
        status = str(row["status"] or "")
        external_ref = str(row["external_ref"] or "")
        if status == "queued":
            threading.Thread(target=execute_submitted_job, args=(job_id,), daemon=True).start()
            scheduled += 1
        elif status in ("running", "waiting_external") and cap.get("runtime") == "http" \
                and cap.get("async") and external_ref:
            threading.Thread(target=resume_submitted_job, args=(job_id,), daemon=True).start()
            scheduled += 1
        else:
            node_job_service.update_job(job_id, status="failed", progress=100,
                                        error="interrupted by server restart; resubmit")
            failed += 1
    return {"scheduled": scheduled, "failed": failed}


async def recover_capability_jobs() -> dict:
    node_job_service.ensure_schema()
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT job_id, capability, status, external_ref FROM node_jobs "
            "WHERE status IN ('queued','running','waiting_external')"
        ).fetchall()
    scheduled, failed = 0, 0
    for row in rows:
        job_id = str(row["job_id"])
        capability_id = str(row["capability"] or "")
        cap = get_capability(capability_id)
        if not cap:
            continue
        status = str(row["status"] or "")
        external_ref = str(row["external_ref"] or "")
        if status == "queued":
            asyncio.create_task(asyncio.to_thread(execute_submitted_job, job_id))
            scheduled += 1
        elif status in ("running", "waiting_external") and cap.get("runtime") == "http" \
                and cap.get("async") and external_ref:
            asyncio.create_task(asyncio.to_thread(resume_submitted_job, job_id))
            scheduled += 1
        else:
            node_job_service.update_job(job_id, status="failed", progress=100,
                                        error="interrupted by server restart; resubmit")
            failed += 1
    if scheduled or failed:
        print("[capability] recovery scheduled=" + str(scheduled) + " failed=" + str(failed))
    return {"scheduled": scheduled, "failed": failed}


def cancel_job(job_id: str) -> dict:
    job = node_job_service.get_job(job_id)
    if not job:
        raise KeyError("job not found")
    if str(job.get("status") or "") not in ("queued", "running", "waiting_external"):
        raise ValueError("job cannot be cancelled")
    cap = get_capability(str(job.get("capability") or ""))
    worker_job_id = str(job.get("external_ref") or "")
    if cap and cap.get("runtime") == "http" and cap.get("async") and worker_job_id:
        try:
            import httpx
            endpoint = str(cap.get("endpoint") or "").rstrip("/")
            with httpx.Client(timeout=10, trust_env=False) as client:
                client.post(endpoint + "/jobs/" + worker_job_id + "/cancel",
                            headers=_worker_headers(cap))
        except Exception:
            pass
    return node_job_service.cancel_job(job_id)


def job_status(job_id: str) -> dict | None:
    return node_job_service.get_job(job_id)
