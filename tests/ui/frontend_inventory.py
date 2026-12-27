"""Real-login frontend control inventory and smoke checks.

Usage:
  SASES_BASE_URL=http://127.0.0.1:18001 UI_PROBE_USER=... UI_PROBE_PASS=... \
  python tests/ui/frontend_inventory.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("SASES_BASE_URL", "http://127.0.0.1:18001")
EDGE = os.environ.get("SASES_EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
USER = os.environ["UI_PROBE_USER"]
PASS = os.environ["UI_PROBE_PASS"]
OUT = Path(os.environ.get("SASES_UI_INVENTORY_OUT", r"D:\SASES-Tasks\frontend_controls.json"))


def inventory(page):
    return page.evaluate(
        """() => {
          const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
          const rows = [];
          const add = (sel, kind) => document.querySelectorAll(sel).forEach((el) => {
            if (!visible(el)) return;
            rows.push({
              kind, tag: el.tagName, id: el.id || '', name: el.getAttribute('name') || '',
              type: el.getAttribute('type') || '', placeholder: el.getAttribute('placeholder') || '',
              text: (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim().slice(0, 120),
              disabled: !!el.disabled, hidden: !!el.hidden
            });
          });
          add('button', 'button'); add('input', 'input'); add('textarea', 'textarea');
          add('select', 'select'); add('[role=button]', 'role_button');
          add('[contenteditable=true]', 'contenteditable');
          return rows;
        }"""
    )


def main():
    print({"base": BASE, "user": USER, "out": str(OUT)})
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True, args=["--disable-gpu"])
        context = browser.new_context(viewport={"width": 1500, "height": 950})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))
        page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)

        page.goto(BASE + "/static/login.html", wait_until="domcontentloaded", timeout=60000)
        login_controls = inventory(page)
        page.locator("#agree-checkbox").check()
        page.locator("#login-username").fill(USER)
        page.locator("#login-password").fill(PASS)
        page.locator("#login-btn").click()
        page.wait_for_timeout(5000)
        token = page.evaluate("() => localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token') || ''")
        logged_in = bool(token) and ("app" in page.url or page.locator("#main-app").count() > 0)
        main_url = page.url
        main_controls = inventory(page)
        main_title = page.title()

        page.goto(BASE + "/static/node_editor.html", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        node_controls = inventory(page)
        node_status = page.locator("#status").inner_text() if page.locator("#status").count() else ""
        node_banner = page.locator("#clusterBanner").inner_text() if page.locator("#clusterBanner").count() else ""

        page.goto(BASE + "/static/link.html", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        link_controls = inventory(page)

        result = {
            "logged_in": logged_in,
            "main_url": main_url,
            "main_title": main_title,
            "login_controls": login_controls,
            "main_controls": main_controls,
            "node_controls": node_controls,
            "node_status": node_status,
            "node_banner": node_banner,
            "link_controls": link_controls,
            "errors": errors[:30],
        }
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({
            "logged_in": logged_in,
            "main_url": main_url,
            "counts": {
                "login": len(login_controls),
                "main": len(main_controls),
                "node": len(node_controls),
                "link": len(link_controls),
            },
            "node_status": node_status,
            "node_banner": node_banner,
            "errors": errors[:10],
            "out": str(OUT),
        }, ensure_ascii=False))
        browser.close()
        return 0 if logged_in and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
