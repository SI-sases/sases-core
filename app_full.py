import os
import time
import uvicorn
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from core.bootstrap import create_app
from core.readonly_guard import install_readonly_guard
from core.dns_fallback import install_configured as _install_dns_fallbacks

_install_dns_fallbacks()

_t0 = time.time()
app = create_app()
install_readonly_guard(app)
try:
    from core.services import wisdom_push_service
    wisdom_push_service.start_watcher()
except Exception:
    pass
print(f"[timing] create_app {time.time()-_t0:.1f}s", flush=True)
try:
    from pathlib import Path as _Path
    from core.db import init_db as _init_db
    from core.services.client_seed_service import ensure_seed as _ensure_seed
    _init_db()
    _seed_n = _ensure_seed(_Path(__file__).resolve().parent)
    print(f"[seed] client seed rows inserted: {_seed_n}", flush=True)
except Exception as _seed_exc:
    print(f"[seed] skipped: {_seed_exc}", flush=True)
try:
    from core.services import hub_sync_service as _hub_sync
    _restored = _hub_sync.restore_sessions()
    if _restored:
        print(f"[hub] restored hub sessions: {_restored}", flush=True)
except Exception as _hub_exc:
    print(f"[hub] session restore skipped: {_hub_exc}", flush=True)

_FORWARD = (os.environ.get("SASES_READ_FORWARD_URL", "") or ("http://127.0.0.1:8001" if os.environ.get("SASES_NODE_ID") == "node-A" else "")).rstrip("/")
_SKIP = ("/health", "/version", "/hive", "/static", "/docs", "/redoc", "/openapi", "/metrics", "/identity", "/messages/envelopes")

# Same-account device/transfer routes must converge on the hub account.  When
# this local runtime has an active hub login watcher, relay /devices and
# /transfer to hub instead of reading/writing a device-local table.  The hub
# bearer token is read from the in-memory watcher only and is never returned
# to the browser.
@app.middleware("http")
async def hub_device_transfer_proxy(request: Request, call_next):
    path = request.url.path
    if not (path == "/devices" or path.startswith("/devices/") or path == "/transfer" or path.startswith("/transfer/")):
        return await call_next(request)
    auth = request.headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        return await call_next(request)
    try:
        from jose import jwt
        from core.security import SECRET_KEY
        payload = jwt.decode(auth[7:].strip(), SECRET_KEY, algorithms=["HS256"])
        local_user_id = int(payload.get("sub"))
    except Exception:
        return await call_next(request)
    try:
        from core.services import hub_sync_service
        session = hub_sync_service.get_hub_session(local_user_id)
    except Exception:
        session = None
    if not session:
        return await call_next(request)
    try:
        import httpx
        headers = {}
        for key, value in request.headers.items():
            if key.lower() in ("host", "authorization", "content-length", "connection"):
                continue
            headers[key] = value
        headers["authorization"] = "Bearer " + session["token"]
        body = await request.body() if request.method in ("POST", "PUT", "PATCH") else None
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            upstream = await client.request(
                request.method, session["base"] + path,
                params=list(request.query_params.multi_items()),
                headers=headers, content=body,
            )
        response_headers = {
            k: v for k, v in upstream.headers.items()
            if k.lower() in ("content-type", "cache-control")
        }
        return Response(content=upstream.content, status_code=upstream.status_code,
                        headers=response_headers)
    except Exception as exc:
        return JSONResponse(status_code=502, content={"error": "hub device/transfer proxy unavailable",
                                                       "message": str(exc)[:200]})



@app.middleware("http")
async def forward_reads(request: Request, call_next):
    if not _FORWARD or request.method != "GET" or request.url.path.startswith(_SKIP):
        return await call_next(request)
    import httpx
    url = _FORWARD + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length", "connection")}
    try:
        async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
            r = await client.get(url, headers=headers)
    except Exception as exc:
        return JSONResponse({"error": "read forward failed", "detail": str(exc)}, status_code=503)
    out = {k: v for k, v in r.headers.items() if k.lower() not in ("content-length", "transfer-encoding", "connection")}
    out["X-SASES-Forwarded"] = "1"
    return Response(content=r.content, status_code=r.status_code, headers=out, media_type=r.headers.get("content-type"))


if __name__ == "__main__":
    uvicorn.run("app_full:app", host="0.0.0.0", port=8001)
