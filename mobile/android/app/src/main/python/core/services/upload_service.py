"""Minimal upload directory contract for the mobile capability runtime."""
from __future__ import annotations

import os

UPLOAD_DIR = os.environ.get("SASES_UPLOAD_DIR") or os.path.join(os.getcwd(), "uploads")
