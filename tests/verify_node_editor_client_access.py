import json
import sqlite3
from core.security import create_access_token
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8001"
GRAPH = "g_9559c7c79365c523"
TOKEN = create_access_token(1)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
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
      saveVisible: !!(document.querySelector('#saveGraph') && document.querySelector('#saveGraph').offsetParent !== null),
      openWisdom: (document.querySelector('#openWisdom') || {}).getAttribute ? document.querySelector('#openWisdom').getAttribute('onclick') : ''
    })""")
    page.click("#saveGraph")
    page.wait_for_timeout(1800)
    after = page.evaluate("() => ({ status: (document.querySelector('#status') || {}).innerText || '' })")

    page.click('[data-cap="more"]')
    page.wait_for_timeout(300)
    page.locator('#moreMenu [data-more="run"]').click()
    confirm = {"visible": False, "text": ""}
    for _ in range(30):
        page.wait_for_timeout(500)
        confirm = page.evaluate("() => ({ visible: !!(document.querySelector('#runConfirm') && !document.querySelector('#runConfirm').hidden), text: (document.querySelector('#runConfirmText') || {}).innerText || '' })")
        if confirm.get("visible"):
            break
    if confirm.get("visible"):
        page.click("#runConfirmGo")
    run_status = ""
    for _ in range(80):
        page.wait_for_timeout(500)
        run_status = page.evaluate("() => (document.querySelector('#status') || {}).innerText || ''")
        if "运行 completed" in run_status or "运行 failed" in run_status or "运行 partial" in run_status:
            break
    page.wait_for_timeout(800)
    after_run = page.evaluate("() => ({ status: (document.querySelector('#status') || {}).innerText || '' })")
    browser.close()

c = sqlite3.connect("users.db")
row = c.execute("SELECT version,status FROM node_graphs WHERE graph_uid=?", (GRAPH,)).fetchone()
c.close()
print("BEFORE", json.dumps(before, ensure_ascii=False))
print("AFTER_SAVE", json.dumps(after, ensure_ascii=False))
print("CONFIRM", json.dumps(confirm, ensure_ascii=False))
print("AFTER_RUN", json.dumps(after_run, ensure_ascii=False))
print("DB", json.dumps({"version": row[0] if row else None, "status": row[1] if row else None}, ensure_ascii=False))
print("ERRORS", json.dumps(errors[:10], ensure_ascii=False))
