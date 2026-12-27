import json
from core.security import create_access_token
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8001"
TOKEN = create_access_token(1)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1200, "height": 900})
    ctx.add_init_script(
        "localStorage.setItem('sases_token', %s);"
        "localStorage.setItem('sases_username','user1');"
        "localStorage.setItem('sases_user_id','1');" % json.dumps(TOKEN)
    )
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append("PAGEERROR " + str(e)))
    page.on("console", lambda m: errors.append("CONSOLE " + m.type + " " + m.text) if m.type == "error" else None)
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(9000)
    state = page.evaluate("""async () => {
      try {
        const r = await navigator.serviceWorker.getRegistration('/static/');
        return { hasReg: !!r, scope: r && r.scope,
                 installing: !!(r && r.installing), waiting: !!(r && r.waiting),
                 active: !!(r && r.active), controller: !!navigator.serviceWorker.controller };
      } catch (e) { return { error: String(e) }; }
    }""")
    print("SW_STATE", json.dumps(state, ensure_ascii=False))
    print("ERRORS", json.dumps(errors[:10], ensure_ascii=False))
    browser.close()
