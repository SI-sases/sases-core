"""Read-only node editor load smoke in a real browser."""
from __future__ import annotations

import json
import os
from urllib.parse import quote
from playwright.sync_api import sync_playwright

BASE = os.environ.get("SASES_BASE_URL", "http://127.0.0.1:8001").rstrip("/")
EDGE = os.environ.get("SASES_EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
USER = os.environ.get("SASES_LOGIN_USER", "")
PASSWORD = os.environ.get("SASES_LOGIN_PASSWORD", "")
GRAPH_UID = os.environ.get("SASES_GRAPH_UID", "")


def main() -> int:
    if not USER or not PASSWORD:
        raise SystemExit("SASES_LOGIN_USER and SASES_LOGIN_PASSWORD are required")
    result = {"checks": {}, "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True, args=["--disable-gpu"])
        context = browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
        page = context.new_page()
        page.on("pageerror", lambda e: result["errors"].append(str(e)))
        page.goto(BASE + "/static/login.html", wait_until="commit", timeout=60000)
        page.fill("#login-username", USER)
        page.fill("#login-password", PASSWORD)
        if not page.is_checked("#agree-checkbox"):
            page.check("#agree-checkbox")
        page.click("#login-btn")
        page.wait_for_url("**/static/app.html", timeout=30000)
        page.wait_for_selector("#main-app", state="visible", timeout=15000)
        page.close()
        editor = context.new_page()
        editor.on("pageerror", lambda e: result["errors"].append(str(e)))
        editor_url = BASE + "/static/node_editor.html"
        if GRAPH_UID:
            editor_url += "?graph_uid=" + quote(GRAPH_UID) + "&readonly=1"
        editor.goto(editor_url, wait_until="commit", timeout=60000)
        editor.wait_for_timeout(3000)
        result["url"] = editor.url
        result["title"] = editor.title()
        result["checks"]["title"] = "节点编辑器" in editor.title()
        result["checks"]["main_exists"] = editor.locator("main").count() > 0
        result["checks"]["main_visible"] = editor.locator("main").is_visible() if result["checks"]["main_exists"] else False
        result["checks"]["save_button"] = editor.locator("#saveGraph").count() > 0
        result["checks"]["status_exists"] = editor.locator("#status").count() > 0
        result["checks"]["status"] = editor.locator("#status").inner_text()[:200] if result["checks"]["status_exists"] else None
        result["checks"]["no_pageerror"] = not result["errors"]
        browser.close()
    result["passed"] = all(v for k, v in result["checks"].items() if isinstance(v, bool))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
