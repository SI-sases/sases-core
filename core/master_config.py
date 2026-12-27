"""Single source for the cloud master endpoint.

Order: explicit environment, client_config.json, local fallback only for a
node that is itself the Hive master. Other nodes must configure a master so an
empty value remains visible as a configuration error.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def _config() -> dict:
    root = Path(__file__).resolve().parents[1]
    for name in ("client_config.json", "client_config.example.json"):
        path = root / name
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}


def master_url() -> str:
    from urllib.parse import urlparse
    cfg = _config()
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if base and urlparse(base).hostname == "127.0.0.1":
        return base
    for key in ("SASES_MASTER_URL", "HIVE_MASTER"):
        value = os.environ.get(key, "").strip().rstrip("/")
        if value:
            return value
    cfg = _config()
    for key in ("master_url", "hive_master", "cloud_url", "base_url"):
        value = str(cfg.get(key) or "").strip().rstrip("/")
        if value:
            return value
    if os.environ.get("HIVE_ROLE", "").strip().lower() == "master":
        port = os.environ.get("SASES_PORT", "8001").strip() or "8001"
        return f"http://127.0.0.1:{port}"
    return ""


def normalize_client_config(root=None) -> bool:
    """Migrate legacy HZ public endpoints when base_url is the HZ internal address.

    Older remote-B installs carried public/legacy master_url, hive_peers and
    update_manifest_url values beside an internal base_url. Keep those fields in
    sync so every consumer uses the same HZ internal endpoint.
    """
    from urllib.parse import urlparse
    root = Path(root or Path(__file__).resolve().parents[1])
    path = root / "client_config.json"
    try:
        cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return False
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base or urlparse(base).hostname != "127.0.0.1":
        return False
    desired = {
        "master_url": base,
        "hive_peers": [base],
        "update_manifest_url": base + "/static/downloads/client_version.json",
    }
    changed = any(cfg.get(k) != v for k, v in desired.items())
    if changed:
        cfg.update(desired)
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    # Explicit .env/environment values override client_config in master_url().
    # For an HZ-internal base, keep those runtime overrides on the same endpoint.
    os.environ["SASES_MASTER_URL"] = base
    os.environ["HIVE_MASTER"] = base
    os.environ["SASES_HIVE_PEERS"] = base
    return changed


def hive_peers() -> list[str]:
    from urllib.parse import urlparse
    cfg_head = _config()
    base_head = str(cfg_head.get("base_url") or "").strip().rstrip("/")
    if base_head and urlparse(base_head).hostname == "127.0.0.1":
        return [base_head]
    raw = os.environ.get("SASES_HIVE_PEERS", "").strip()
    if raw:
        return [x.strip().rstrip("/") for x in raw.split(",") if x.strip()]
    cfg = _config()
    values = cfg.get("hive_peers")
    if isinstance(values, list):
        return [str(x).strip().rstrip("/") for x in values if str(x).strip()]
    master = master_url()
    return [master] if master else []
