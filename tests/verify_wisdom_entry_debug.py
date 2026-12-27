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
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(BASE + "/static/app.html#wisdom", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(4000)
    auto = page.evaluate("""() => ({
      hash: location.hash,
      openFn: typeof window.openWisdomMap,
      subpageText: (document.querySelector('#subpage-content')?.innerText || '').slice(0, 300),
      hasWisdom: document.body.innerText.includes('智维空间'),
      subpageVisible: (() => { const el = document.querySelector('#subpage-content'); return el ? !!el.offsetParent : false; })()
    })""")
    page.evaluate("() => window.openWisdomMap && window.openWisdomMap()")
    page.wait_for_timeout(2500)
    manual = page.evaluate("""() => ({
      hash: location.hash,
      subpageText: (document.querySelector('#subpage-content')?.innerText || '').slice(0, 300),
      hasWisdom: document.body.innerText.includes('智维空间'),
      subpageVisible: (() => { const el = document.querySelector('#subpage-content'); return el ? !!el.offsetParent : false; })()
    })""")
    print("AUTO", json.dumps(auto, ensure_ascii=True)[:1500])
    print("MANUAL", json.dumps(manual, ensure_ascii=True)[:1500])
    print("ERRORS", json.dumps(errors[:10], ensure_ascii=True))
    browser.close()
