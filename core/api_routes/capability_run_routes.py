"""Typed capability registry, invocation and job status API."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from pydantic import BaseModel

from ..auth_service import SECRET_KEY
from ..services import capability_service, node_job_service

router = APIRouter(prefix="/capabilities", tags=["capabilities"])
security = HTTPBearer()


def _user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> int:
    try:
        return int(jwt.decode(credentials.credentials, SECRET_KEY, algorithms=["HS256"]).get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")


class CapabilityRunBody(BaseModel):
    inputs: list = []
    params: dict = {}
    graph_uid: str = ""
    node_id: str = ""


@router.get("")
async def list_capabilities(user_id: int = Depends(_user)):
    return {"capabilities": capability_service.list_capabilities(),
            "protocol": capability_service.PROTOCOL}


@router.post("/{capability_id}/run")
async def run_capability(capability_id: str, body: CapabilityRunBody | None = None,
                         user_id: int = Depends(_user)):
    body = body or CapabilityRunBody()
    try:
        return await asyncio.to_thread(
            capability_service.run_capability, user_id, capability_id,
            body.inputs, body.params, body.graph_uid, body.node_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)[:300]) from exc


@router.post("/{capability_id}/submit")
async def submit_capability(capability_id: str, body: CapabilityRunBody | None = None,
                            user_id: int = Depends(_user)):
    body = body or CapabilityRunBody()
    try:
        job = capability_service.submit_capability(
            user_id, capability_id, body.inputs, body.params, body.graph_uid, body.node_id)
        asyncio.create_task(asyncio.to_thread(capability_service.execute_submitted_job, job["job_id"]))
        return {"ok": True, "job": job}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)[:300]) from exc


@router.get("/jobs/{job_id}")
async def capability_job(job_id: str, user_id: int = Depends(_user)):
    job = node_job_service.get_job(job_id)
    if not job or int(job.get("user_id") or 0) != int(user_id):
        raise HTTPException(status_code=404, detail="job not found")
    return {"job": job}


@router.post("/jobs/{job_id}/cancel")
async def cancel_capability_job(job_id: str, user_id: int = Depends(_user)):
    job = node_job_service.get_job(job_id)
    if not job or int(job.get("user_id") or 0) != int(user_id):
        raise HTTPException(status_code=404, detail="job not found")
    try:
        return {"job": capability_service.cancel_job(job_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
