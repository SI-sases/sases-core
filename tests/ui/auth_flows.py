"""Remote-B auth flow smoke: register, bad login, logout, reset, login, session expiry."""
from __future__ import annotations

import json
import os
import time

from playwright.sync_api import sync_playwright

BASE = os.environ.get("SASES_BASE_URL", "http://127.0.0.1:18001")
EDGE = os.environ.get("SASES_EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
stamp = time.strftime("%H%M%S")
USER = "ui_probe_" + stamp
PASSWORD = "UiProbe73x"
NEW_PASSWORD = "UiProbe74y"
EMAIL = USER + "@example.com"


def main():
    result = {"user": USER, "steps": {}, "dialogs": [], "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True, args=["--disable-gpu"])
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda e: result["errors"].append("pageerror:" + str(e)))
        page.on("console", lambda m: result["errors"].append("console:" + m.text) if m.type == "error" else None)
        page.on("dialog", lambda d: (result["dialogs"].append(d.message), d.accept()))

        page.goto(BASE + "/static/login.html?v=73", wait_until="domcontentloaded", timeout=60000)
        page.locator("#go-register").click()
        page.wait_for_timeout(300)
        result["steps"]["register_form_active"] = page.evaluate("() => document.querySelector('.login-form.active')?.id")
        page.locator("#reg-username").fill(USER)
        page.locator("#reg-password").fill(PASSWORD)
        page.locator("#reg-password2").fill(PASSWORD)
        page.locator("#reg-email").fill(EMAIL)
        page.locator("#reg-submit").click()
        page.wait_for_timeout(10000)
        result["steps"]["after_register_url"] = page.url
        result["steps"]["after_register_token"] = bool(page.evaluate("() => localStorage.getItem('sases_token')"))

        page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2500)
        page.locator(".nav-btn[data-view='me']").click()
        page.wait_for_timeout(1000)
        result["steps"]["me_settings_present"] = page.locator("#menu-settings").count()
        if page.locator("#menu-settings").count():
            page.locator("#menu-settings").click()
            page.wait_for_timeout(800)
        result["steps"]["settings_logout_present"] = page.locator("#set-logout").count()
        if page.locator("#set-logout").count():
            page.locator("#set-logout").click()
            page.wait_for_timeout(2500)
        result["steps"]["after_logout_token"] = bool(page.evaluate("() => localStorage.getItem('sases_token')"))
        result["steps"]["after_logout_url"] = page.url

        page.goto(BASE + "/static/login.html?v=73", wait_until="domcontentloaded", timeout=60000)
        page.locator("#agree-checkbox").check()
        page.locator("#login-username").fill(USER)
        page.locator("#login-password").fill("WrongPass123")
        page.locator("#login-btn").click()
        page.wait_for_timeout(1500)
        result["steps"]["bad_login_token"] = bool(page.evaluate("() => localStorage.getItem('sases_token')"))
        result["steps"]["bad_login_url"] = page.url

        page.locator("#forgot-password").click()
        page.wait_for_timeout(300)
        result["steps"]["reset_form_active"] = page.evaluate("() => document.querySelector('.login-form.active')?.id")
        page.locator("#reset-username").fill(USER)
        page.locator("#reset-email").fill(EMAIL)
        page.locator("#reset-password").fill(NEW_PASSWORD)
        page.locator("#reset-submit").click()
        page.wait_for_timeout(2500)
        result["steps"]["after_reset_form"] = page.evaluate("() => document.querySelector('.login-form.active')?.id")

        page.locator("#agree-checkbox").check()
        page.locator("#login-username").fill(USER)
        page.locator("#login-password").fill(NEW_PASSWORD)
        page.locator("#login-btn").click()
        page.wait_for_timeout(4000)
        result["steps"]["login_new_password_url"] = page.url
        result["steps"]["login_new_password_token"] = bool(page.evaluate("() => localStorage.getItem('sases_token')"))

        page.evaluate("() => localStorage.removeItem('sases_token')")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        result["steps"]["session_expired_token"] = bool(page.evaluate("() => localStorage.getItem('sases_token')"))
        result["steps"]["session_expired_url"] = page.url
        result["steps"]["session_login_visible"] = page.locator("#login-btn").count() > 0 or page.locator("#view-login").is_visible() if page.locator("#view-login").count() else False

        browser.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["steps"].get("after_register_token") and result["steps"].get("login_new_password_token") else 1


if __name__ == "__main__":
    raise SystemExit(main())
