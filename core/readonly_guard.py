"""Enforce read-only JWT scope on a small allowlist of GET endpoints."""
from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from jose import jwt

from .security import SECRET_KEY

READONLY_PATHS = frozenset({
    "/base/facilities",
    "/pet/list",
    "/credits/balance",
    "/yunchong/tasks",
    "/yunchong/refresh-info",
    "/node-workspace/recommend",
})


def install_readonly_guard(app) -> None:
    @app.middleware("http")
    async def readonly_token_guard(request: Request, call_next):
        authorization = str(request.headers.get("authorization") or "")
        if not authorization.lower().startswith("bearer "):
            return await call_next(request)
        raw = authorization.split(None, 1)[1].strip()
        try:
            payload = jwt.decode(raw, SECRET_KEY, algorithms=["HS256"])
        except Exception:
            return await call_next(request)
        if payload.get("scope") != "read_only":
            return await call_next(request)
        if request.method not in ("GET", "HEAD") or request.url.path not in READONLY_PATHS:
            return JSONResponse(
                {"detail": "read-only token cannot access this resource"},
                status_code=403,
            )
        return await call_next(request)
