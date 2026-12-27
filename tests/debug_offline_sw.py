import json
from core.security import create_access_token
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8001"
TOKEN = create_access_token(1)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
ASSETS = [
    '/static/index.html', '/static/offline.html', '/static/app.html?v=20261221i',
    '/static/app_shell.html', '/static/transfer.html?v=20261221c',
    '/static/dist/app.min.js?v=20261221z', '/static/favicon.svg',
    '/static/modules/main.js', '/static/modules/api.js', '/static/modules/auth.js',
    '/static/modules/messages.js', '/static/modules/chat.js', '/static/modules/chat_actions.js',
    '/static/modules/contacts.js', '/static/modules/discover.js', '/static/modules/me.js',
    '/static/modules/utils.js'
]

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1200, "height": 900})
    workers = []
    ctx.on("serviceworker", lambda w: workers.append(w))
    ctx.add_init_script(
        "localStorage.setItem('sases_token', %s);"
        "localStorage.setItem('sases_username','user1');"
        "localStorage.setItem('sases_user_id','1');" % json.dumps(TOKEN)
    )
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("ServiceWorker.enable")
    cdp.send("Log.enable")
    cdp.on("ServiceWorker.workerErrorReported", lambda ev: print("SW_ERROR", json.dumps(ev, ensure_ascii=False)[:1000]))
    cdp.on("ServiceWorker.workerVersionUpdated", lambda ev: print("SW_VERSIONS", json.dumps(ev, ensure_ascii=False)[:2000]))
    cdp.on("Log.entryAdded", lambda ev: print("LOG", json.dumps(ev, ensure_ascii=False)[:1000]))
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(9000)
    print("WORKERS", [w.url for w in workers])
    for i, w in enumerate(workers):
        try:
            w.on("console", lambda msg, i=i: print("SW_CONSOLE", i, msg.type, str(msg.text)[:500]))
        except Exception as exc:
            print("SW_CONSOLE_HOOK_ERR", str(exc)[:200])
    for i, w in enumerate(workers):
        try:
            print("WORKER", i, w.evaluate("""async () => {
              const reg = self.registration;
              return { installing: reg.installing && reg.installing.state,
                       waiting: reg.waiting && reg.waiting.state,
                       active: reg.active && reg.active.state };
            }"""))
        except Exception as exc:
            print("WORKER_EVAL_ERR", i, str(exc)[:300])
    cache_state = page.evaluate("""async () => {
      const urls = %s;
      const out = { cached: [], failed: [], keys: [] };
      try { out.keys = await caches.keys(); } catch (e) { out.keys_error = String(e); }
      try {
        const c = await caches.open('sases-cache-v174');
        const keys = await c.keys();
        out.cached = keys.map(r => r.url);
      } catch (e) { out.cache_error = String(e); }
      try {
        const c = await caches.open('sases-debug');
        for (const u of urls) {
          try { const r = await fetch(u, {cache:'no-store'}); out.cached.push([u, r.status]); }
          catch (e) { out.failed.push([u, String(e)]); }
        }
        try { await c.addAll(urls); out.add_all = 'OK'; }
        catch (e) { out.add_all = 'ERR ' + String(e); }
      } catch (e) { out.add_all_outer = String(e); }
      return out;
    }""" % json.dumps(ASSETS))
    print("CACHE_STATE", json.dumps(cache_state, ensure_ascii=False)[:4000])
    browser.close()
