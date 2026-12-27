import sqlite3
import urllib.request
from core.security import decrypt_api_key
c = sqlite3.connect("users.db")
for name, encrypted in c.execute("select name, api_key_encrypted from model_configs"):
    k = decrypt_api_key(encrypted)
    req = urllib.request.Request("https://api.deepseek.com/v1/models", headers={"Authorization": "Bearer " + k})
    try:
        print(name, "status", urllib.request.urlopen(req, timeout=15).status)
    except Exception as exc:
        print(name, "error", type(exc).__name__, str(exc)[:200])
