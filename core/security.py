# core/security.py
import os
import base64
import secrets
import string
import hmac
import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from jose import jwt, JWTError
from passlib.context import CryptContext


def _load_jwt_secret():
    supplied = os.environ.get("JWT_SECRET") or os.environ.get("SASES_SECRET_KEY")
    if supplied and not supplied.startswith(("change-me", "sases-dev-")):
        return supplied
    path = Path(os.environ.get("SASES_JWT_SECRET_FILE") or
                Path(__file__).resolve().parents[1] / "data" / ".jwt_secret")
    try:
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        path.parent.mkdir(parents=True, exist_ok=True)
        value = secrets.token_urlsafe(48)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(value, encoding="utf-8")
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return value
    except OSError:
        # Last-resort process-local secret. Sessions do not survive restart,
        # but a public fixed default is never used.
        return secrets.token_urlsafe(48)


SECRET_KEY = _load_jwt_secret()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "43200"))
REFRESH_TOKEN_EXPIRE_MINUTES = int(os.environ.get("REFRESH_TOKEN_EXPIRE_MINUTES", "43200"))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def create_access_token(user_id: int, expires_minutes: int = ACCESS_TOKEN_EXPIRE_MINUTES) -> str:
    expire = datetime.utcnow() + timedelta(minutes=expires_minutes)
    payload = {"sub": str(user_id), "exp": expire}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

def create_readonly_access_token(user_id: int, expires_minutes: int = ACCESS_TOKEN_EXPIRE_MINUTES) -> str:
    expire = datetime.utcnow() + timedelta(minutes=expires_minutes)
    payload = {"sub": str(user_id), "exp": expire, "scope": "read_only"}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        return None

def generate_sases_id() -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "sases_" + ''.join(secrets.choice(alphabet) for _ in range(8))

def _api_key_fernet():
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(hashlib.sha256(("sases-api-key-v2:" + str(SECRET_KEY)).encode()).digest())
    return Fernet(key)

def encrypt_api_key(api_key: str) -> str:
    if not api_key:
        return ""
    return "v2:" + _api_key_fernet().encrypt(str(api_key).encode()).decode()

def decrypt_api_key(encrypted: str) -> str:
    value = str(encrypted or "")
    if value.startswith("v2:"):
        return _api_key_fernet().decrypt(value[3:].encode()).decode()
    # Legacy rows used base64 before the versioned Fernet format.
    return base64.b64decode(value.encode()).decode()

def normalize_provider(provider: str) -> str:
    """将供应商名称标准化，兼容大小写、空格、连字符等"""
    p = provider.lower().replace(" ", "").replace("-", "").replace("_", "")
    if p in ("deepseek", "deepseekai", "deepseekchat"):
        return "deepseek"
    elif p in ("kimi", "moonshot", "moonshotai"):
        return "moonshot"
    elif p in ("openai", "gpt", "chatgpt"):
        return "openai"
    elif p in ("claude", "anthropic"):
        return "claude"
    elif p in ("qwen", "dashscope", "aliyun", "alibaba", "qwenai"):
        return "qwen"
    elif p in ("zhipu", "zhipuai", "bigmodel", "glm"):
        return "zhipu"
    else:
        return p

# 签名密钥：从环境变量读取，若不存在则生成随机密钥（仅内存，不写文件）
SIGN_KEY = os.environ.get("SIGN_KEY", "").encode()
if not SIGN_KEY:
    SIGN_KEY = os.urandom(32)  # 每次启动都会不同，适合开发环境

def sign_state(data: str) -> str:
    return hmac.new(SIGN_KEY, data.encode(), hashlib.sha256).hexdigest()

def verify_state(data: str, signature: str) -> bool:
    expected = sign_state(data)
    return hmac.compare_digest(expected, signature)
