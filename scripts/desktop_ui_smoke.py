"""Read-only desktop app smoke for the local SASES web UI."""
from __future__ import annotations

import json
import os
from playwright.sync_api import sync_playwright

BASE = os.environ.get("SASES_BASE_URL", "http://127.0.0.1:8001").rstrip("/")
EDGE = os.environ.get("SASES_EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
USER = os.environ.get("SASES_LOGIN_USER", "")
PASSWORD = os.environ.get("SASES_LOGIN_PASSWORD", "")


def main() -> int:
    if not USER or not PASSWORD:
        raise SystemExit("SASES_LOGIN_USER and SASES_LOGIN_PASSWORD are required")
    result = {"checks": {}, "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True, args=["--disable-gpu"])
        page = browser.new_page(viewport={"width": 1280, "height": 900}, service_workers="block")
        page.on("pageerror", lambda e: result["errors"].append(str(e)))
        page.goto(BASE + "/static/login.html", wait_until="commit", timeout=60000)
        page.wait_for_selector("#login-username", timeout=15000)
        page.fill("#login-username", USER)
        page.fill("#login-password", PASSWORD)
        if not page.is_checked("#agree-checkbox"):
            page.check("#agree-checkbox")
        page.click("#login-btn")
        page.wait_for_url("**/static/app.html", timeout=30000)
        page.wait_for_selector("#main-app", state="visible", timeout=15000)
        result["checks"]["login"] = True
        for view in ("messages", "contacts", "discover", "me"):
            page.click('.nav-btn[data-view="' + view + '"]')
            page.wait_for_timeout(600)
            result["checks"][view] = page.locator("#view-" + view).evaluate(
                "e => e.classList.contains('active') && getComputedStyle(e).display !== 'none'"
            )
        result["checks"]["main_visible"] = page.locator("#main-app").is_visible()
        result["checks"]["no_pageerror"] = not result["errors"]
        browser.close()
    result["passed"] = all(bool(v) for v in result["checks"].values())
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
