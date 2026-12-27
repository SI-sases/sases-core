# core/api_routes/file_reference_routes.py
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError

from ..auth_service import SECRET_KEY
from ..services import file_reference_service

router = APIRouter(prefix="/files", tags=["files"])
security = HTTPBearer()


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return int(payload.get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")


@router.get("/mentions")
def file_mentions(
    q: str = "",
    limit: int = 20,
    user_id: int = Depends(get_current_user),
):
    """Path-only @file completion for the authenticated SASES user.

    This endpoint is deliberately synchronous so FastAPI runs the bounded
    workspace index in its threadpool instead of blocking the event loop.
    """
    return file_reference_service.list_mentions(q, limit)
