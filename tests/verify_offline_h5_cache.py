import json
from core.security import create_access_token
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8001"
TOKEN = create_access_token(1)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def fetch_conversations(page, token):
    return page.evaluate(
        """async (token) => {
          try {
            const r = await fetch('/messages/conversations', {
              headers: { Authorization: 'Bearer ' + token }
            });
            const text = await r.text();
            return { ok: r.ok, status: r.status,
                     offline: r.headers.get('X-SASES-Offline-Cache') || '',
                     body: text.slice(0, 120) };
          } catch (e) { return { error: String(e) }; }
        }""",
        token,
    )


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
    page.wait_for_timeout(2500)

    online = fetch_conversations(page, TOKEN)
    messages_online = page.evaluate(
        """async (token) => {
          try {
            const r = await fetch('/messages/conversations/750/messages?limit=20', {
              headers: { Authorization: 'Bearer ' + token }
            });
            return { ok: r.ok, status: r.status, offline: r.headers.get('X-SASES-Offline-Cache') || '' };
          } catch (e) { return { error: String(e) }; }
        }""",
        TOKEN,
    )
    page.wait_for_timeout(1000)
    cached_count = page.evaluate(
        "() => Object.keys(localStorage).filter(k => k.startsWith('sases_offline_v1:')).length"
    )

    ctx.set_offline(True)
    cached = fetch_conversations(page, TOKEN)
    messages_cached = page.evaluate(
        """async (token) => {
          try {
            const r = await fetch('/messages/conversations/750/messages?limit=20', {
              headers: { Authorization: 'Bearer ' + token }
            });
            return { ok: r.ok, status: r.status, offline: r.headers.get('X-SASES-Offline-Cache') || '' };
          } catch (e) { return { error: String(e) }; }
        }""",
        TOKEN,
    )

    page.evaluate("() => localStorage.setItem('sases_user_id','2')")
    other_user = fetch_conversations(page, TOKEN)
    page.evaluate("() => localStorage.setItem('sases_user_id','1')")

    page.evaluate("() => navigator.serviceWorker.ready.then(() => true)")
    page.wait_for_timeout(700)
    page.evaluate("() => navigator.serviceWorker.controller ? true : false")
    ctx.set_offline(True)
    shell = {"reloaded": False, "title": "", "body": ""}
    try:
        page.reload(wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(1800)
        shell = page.evaluate(
            "() => ({reloaded:true, title:document.title, body:(document.body.innerText||'').slice(0,160)})"
        )
    except Exception as exc:
        shell = {"reloaded": False, "error": str(exc)[:240]}
    ctx.set_offline(False)

    print("ONLINE", json.dumps(online, ensure_ascii=False))
    print("MESSAGES_ONLINE", json.dumps(messages_online, ensure_ascii=False))
    print("CACHED_COUNT", cached_count)
    print("OFFLINE", json.dumps(cached, ensure_ascii=False))
    print("MESSAGES_CACHED", json.dumps(messages_cached, ensure_ascii=False))
    print("OTHER_USER", json.dumps(other_user, ensure_ascii=False))
    print("OFFLINE_RELOAD", json.dumps(shell, ensure_ascii=False))
    print("ERRORS", json.dumps(errors[:10], ensure_ascii=False))
    browser.close()
