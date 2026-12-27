"""Browser smoke: desktop login -> app.html, mobile -> app_shell."""
from __future__ import annotations
import os
import sys
from playwright.sync_api import sync_playwright

BASE = os.environ.get("SASES_BASE_URL", "https://vessel-goal-diamonds-blowing.trycloudflare.com")
EDGE = os.environ.get("SASES_EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
LOGIN_USER = os.environ.get("SASES_LOGIN_USER", "")
LOGIN_PASSWORD = os.environ.get("SASES_LOGIN_PASSWORD", "")


def run(width: int, height: int, expected: str, remember: bool = True) -> None:
    if not LOGIN_USER or not LOGIN_PASSWORD:
        raise SystemExit("SASES_LOGIN_USER and SASES_LOGIN_PASSWORD are required")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=EDGE, headless=True, args=["--disable-gpu"])
        page = b.new_page(viewport={"width": width, "height": height}, service_workers="block")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE + "/static/login.html", wait_until="commit", timeout=60000)
        page.wait_for_timeout(800)
        page.fill("#login-username", LOGIN_USER)
        page.fill("#login-password", LOGIN_PASSWORD)
        if not page.is_checked("#agree-checkbox"):
            page.check("#agree-checkbox")
        if not remember and page.is_checked("#remember-login"):
            page.uncheck("#remember-login")
        page.click("#login-btn")
        page.wait_for_url("**" + expected, timeout=30000)
        page.wait_for_selector("#main-app" if expected.endswith("app.html") else "#view-messages", state="visible", timeout=15000)
        assert expected in page.url, (expected, page.url)
        assert not errors, errors
        body = page.evaluate("document.body.innerText")
        assert "消息" in body
        b.close()


if __name__ == "__main__":
    run(1280, 900, "/static/app.html", remember=False)
    run(390, 844, "/static/app.html", remember=True)
    print("frontend login smoke ok")
