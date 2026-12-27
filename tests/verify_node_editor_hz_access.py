import json
import os
from playwright.sync_api import sync_playwright

BASE = "https://sases.example.invalid"
GRAPH = "g_54e2c6a04b571479"
TOKEN = os.environ["SASES_HZ_TOKEN"]
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
    ctx.add_init_script(
        "localStorage.setItem('sases_token', %s);"
        "localStorage.setItem('sases_username','user1');"
        "localStorage.setItem('sases_user_id','1');" % json.dumps(TOKEN)
    )
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(BASE + "/static/node_editor.html?graph_uid=" + GRAPH, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    before = page.evaluate("""() => ({
      status: (document.querySelector('#status') || {}).innerText || '',
      lock: !!document.querySelector('.cdk-lock'),
      bannerHidden: !!(document.querySelector('#clusterBanner') && document.querySelector('#clusterBanner').hidden),
      mainVisible: !!(document.querySelector('main') && document.querySelector('main').offsetParent !== null),
      saveVisible: !!(document.querySelector('#saveGraph') && document.querySelector('#saveGraph').offsetParent !== null)
    })""")
    page.click("#saveGraph")
    page.wait_for_timeout(1800)
    after = page.evaluate("() => ({ status: (document.querySelector('#status') || {}).innerText || '' })")
    browser.close()

print("HZ_BEFORE", json.dumps(before, ensure_ascii=False))
print("HZ_AFTER", json.dumps(after, ensure_ascii=False))
print("HZ_ERRORS", json.dumps(errors[:10], ensure_ascii=False))
