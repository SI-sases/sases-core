from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt

from ..auth_service import SECRET_KEY

router = APIRouter(prefix="/system", tags=["system"])
security = HTTPBearer(auto_error=False)


def _user(credentials: HTTPAuthorizationCredentials | None = Depends(security)) -> int:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        return int(jwt.decode(credentials.credentials, SECRET_KEY, algorithms=["HS256"]).get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")


@router.post("/restart")
async def restart(_: int = Depends(_user)):
    root = Path(__file__).resolve().parents[2]
    if os.environ.get("SASES_SUPERVISED") != "1":
        raise HTTPException(status_code=409, detail="not supervised; start with run_forever.py")
    try:
        (root / "restart_signal.txt").write_text("restart", encoding="utf-8")
    except Exception as exc:
        raise HTTPException(status_code=500, detail="restart signal failed: " + str(exc))
    asyncio.get_running_loop().call_later(1.5, os._exit, 0)
    return {"ok": True, "restarting": True}


@router.get("/target", response_class=HTMLResponse)
async def target_banner(node_id: str = Query("unknown"), nonce: str = Query("")):
    """Visible target identity marker for the desktop target guard."""
    import html as _html
    nid = _html.escape(str(node_id)[:80])
    nc = _html.escape(str(nonce)[:80])
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>SASES TARGET {nid}</title>
<style>body{{margin:0;background:#0b1220;color:#e8f0ff;font-family:system-ui;display:flex;
align-items:center;justify-content:center;height:100vh}}main{{text-align:center}}
h1{{font-size:64px;margin:0;letter-spacing:4px}}h2{{font-size:28px;margin:16px 0 0;color:#8fd3ff}}
p{{font-size:18px;color:#9fb3cc;margin-top:24px}}</style></head>
<body><main><h1>SASES TARGET</h1><h2>NODE {nid}</h2><h2>NONCE {nc}</h2>
<p>This window must be verified before any desktop action.</p></main></body></html>"""


@router.get("/ollama")
def ollama_diagnostics(_: int = Depends(_user)):
    """Read-only local Ollama diagnostics (loaded model, version, log tail)."""
    import re as _re
    import urllib.request as _ur
    root = Path(__file__).resolve().parents[2]
    out = {"ok": True, "api": {}}

    def _get(path, timeout=5):
        try:
            req = _ur.Request("http://127.0.0.1:11434" + path, method="GET")
            with _ur.urlopen(req, timeout=timeout) as resp:
                return {"status": resp.status,
                        "body": json.loads(resp.read().decode("utf-8", "replace"))}
        except Exception as exc:
            return {"error": str(exc)[:300]}

    out["api"]["version"] = _get("/api/version")
    out["api"]["ps"] = _get("/api/ps")
    out["api"]["tags"] = _get("/api/tags")

    def _redact(text):
        text = str(text or "")
        text = _re.sub(r"sk-[A-Za-z0-9_-]+", "sk-***", text)
        text = _re.sub(r"(?i)(api[_-]?key|authorization|bearer|token|password|secret)\s*[:=]\s*\S+",
                       r"\1=***", text)
        return text

    candidates = []
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA"),
                 os.environ.get("USERPROFILE")):
        if base:
            candidates.extend([Path(base) / "Ollama" / "server.log",
                               Path(base) / "Ollama" / "app.log",
                               Path(base) / ".ollama" / "logs" / "server.log"])
    candidates.extend([root / "ollama.log", root / "data" / "ollama.log"])
    logs = []
    seen = set()
    for path in candidates:
        try:
            key = str(path.resolve())
            if key in seen or not path.is_file():
                continue
            seen.add(key)
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            logs.append({"path": str(path), "tail": _redact("\n".join(lines[-80:]))[-6000:]})
        except Exception as exc:
            logs.append({"path": str(path), "error": str(exc)[:200]})
    out["logs"] = logs
    return out


@router.post("/ollama/unload")
def ollama_unload(_: int = Depends(_user)):
    """Unload currently loaded Ollama models so the next request applies options."""
    import urllib.request as _ur
    ps = None
    try:
        with _ur.urlopen("http://127.0.0.1:11434/api/ps", timeout=5) as resp:
            ps = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}
    out = []
    for m in (ps.get("models") or []):
        name = m.get("model") or m.get("name")
        if not name:
            continue
        try:
            req = _ur.Request("http://127.0.0.1:11434/api/generate",
                              data=json.dumps({"model": name, "keep_alive": 0}).encode(),
                              headers={"Content-Type": "application/json"}, method="POST")
            with _ur.urlopen(req, timeout=30) as resp:
                out.append({"model": name, "status": resp.status})
        except Exception as exc:
            out.append({"model": name, "error": str(exc)[:200]})
    return {"ok": True, "unloaded": out}


@router.post("/ollama/create")
async def ollama_create(body: dict, _: int = Depends(_user)):
    """Create a local Ollama model alias with explicit context parameters."""
    import urllib.request as _ur
    name = str(body.get("name") or "").strip()
    src = str(body.get("from") or "").strip()
    if not name or not src:
        raise HTTPException(status_code=400, detail="name/from required")
    params = body.get("parameters") or {}
    try:
        req = _ur.Request("http://127.0.0.1:11434/api/create",
                          data=json.dumps({"model": name, "from": src, "parameters": params}).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with _ur.urlopen(req, timeout=180) as resp:
            raw = resp.read().decode("utf-8", "replace")
        return {"ok": True, "name": name, "from": src, "parameters": params,
                "response": raw[-1000:]}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)[:400])


@router.get("/contract")
async def contract(request: Request):
    """Runtime deployment contract: files, routes, role and node identity."""
    root = Path(__file__).resolve().parents[2]
    version = {}
    try:
        version = json.loads((root / "client_version.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    node = {}
    try:
        node = json.loads((root / "node_identity.json").read_text(encoding="utf-8-sig"))
    except Exception:
        pass
    try:
        paths = set(request.app.openapi().get("paths", {}).keys())
    except Exception:
        paths = {getattr(route, "path", "") for route in request.app.routes}
    features = {
        "desktop_target_guard": (root / "core/services/desktop_target_guard.py").is_file(),
        "target_page": (root / "static/target.html").is_file(),
        "client_ops_actions": (root / "scripts/client_ops_agent.py").is_file(),
        "static_manifest": (root / "data/static_manifest.json").is_file(),
    }
    routes = {name: name in paths for name in (
        "/health", "/version", "/system/target", "/system/contract",
        "/client/ops/claim", "/client/ops/enqueue", "/models/list",
    )}
    return {
        "ok": all(features.values()) and all(routes.values()),
        "version": version.get("version", ""),
        "build": version.get("build", ""),
        "contract_version": 1,
        "role": os.environ.get("SASES_DESKTOP_ROLE", "local"),
        "node_id": os.environ.get("SASES_NODE_ID") or node.get("node_id", ""),
        "features": features,
        "routes": routes,
    }
