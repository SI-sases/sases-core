# core/api_routes/backup_routes.py
import os
import zipfile
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError

from ..auth_service import SECRET_KEY
from .. import backup_service

router = APIRouter(prefix="/backup", tags=["backup"])
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
security = HTTPBearer()


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = int(payload.get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")
    return user_id


@router.get("/list")
async def list_backups(user_id: int = Depends(get_current_user)):
    """列出所有备份文件"""
    backups = backup_service.list_backups()
    return {"backups": backups}


@router.post("/create")
async def create_backup(user_id: int = Depends(get_current_user)):
    """手动创建一次备份"""
    result = backup_service.create_backup()
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("message"))
    return result


@router.post("/cleanup")
async def cleanup_backups(user_id: int = Depends(get_current_user)):
    """清理超过保留天数的备份"""
    result = backup_service.cleanup_old_backups()
    return result


@router.post("/export")
async def export_data(user_id: int = Depends(get_current_user)):
    """导出受控的数据库、uploads、data 和本地配置作为本地备份包。"""
    result = backup_service.create_backup()
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("message"))
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"sases-data_{stamp}.zip"
    path = os.path.join(backup_service.BACKUP_DIR, filename)
    count = 0
    errors = []
    try:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            def add_file(source, arcname):
                nonlocal count
                try:
                    zf.write(source, arcname)
                    count += 1
                except OSError as exc:
                    errors.append(arcname + ": " + str(exc)[:160])
            add_file(os.path.join(backup_service.BACKUP_DIR, result["filename"]), "users.db")
            for folder in ("uploads", "data"):
                base = os.path.join(ROOT, folder)
                if not os.path.isdir(base):
                    continue
                for directory, _, names in os.walk(base):
                    for name in names:
                        source = os.path.join(directory, name)
                        if not os.path.isfile(source):
                            continue
                        add_file(source, os.path.relpath(source, ROOT))
            for name in (".env", "sases_default.env", "node_identity.json", "client_config.json"):
                source = os.path.join(ROOT, name)
                if os.path.isfile(source):
                    add_file(source, name)
    except Exception as exc:
        try:
            os.remove(path)
        except OSError:
            pass
        raise HTTPException(status_code=500, detail="export failed: " + str(exc)[:200]) from exc
    return {"success": True, "filename": filename, "size_bytes": os.path.getsize(path), "files": count,
            "error_count": len(errors), "errors": errors[:50]}


@router.get("/download/{filename}")
async def download_backup(filename: str, user_id: int = Depends(get_current_user)):
    """下载数据库备份或数据导出包；拒绝任意路径和非法文件名。"""
    allowed_db = filename.startswith("users_") and filename.endswith(".db")
    allowed_zip = filename.startswith("sases-data_") and filename.endswith(".zip")
    if "/" in filename or "\\" in filename or not (allowed_db or allowed_zip):
        raise HTTPException(status_code=400, detail="invalid backup filename")
    path = os.path.join(backup_service.BACKUP_DIR, filename)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="backup not found")
    return FileResponse(path, filename=filename, media_type="application/octet-stream")
