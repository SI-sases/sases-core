"""Representative chat/ask browser regression for SASES local web UI.

Run from repo root with the local SASES service on 127.0.0.1:8001:
    .\\venv312\\Scripts\\python.exe scripts\\regression_chat_ui.py
"""
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import sync_playwright

from core.security import create_access_token

BASE = "http://127.0.0.1:8001"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def check_login(browser):
    ctx = browser.new_context(viewport={"width": 900, "height": 800})
    page = ctx.new_page()
    page.goto(BASE + "/static/login.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(1200)
    assert page.locator("#login-btn:visible").count() == 1, "expected exactly one primary login entry"
    assert page.locator("#hz-remote-login:visible").count() == 0, "hz-remote-login must not be visible"
    body = page.locator("body").inner_text()
    assert "本地模式" not in body, "local mode must not be visible on login"
    ctx.close()
    print("PASS login-single-entry")


def check_budget_contract():
    with urllib.request.urlopen(BASE + "/openapi.json", timeout=20) as resp:
        data = json.loads(resp.read().decode())
    schemas = (data.get("components") or {}).get("schemas") or {}
    for name in ("SendMessageRequest", "StreamMessageRequest"):
        prop = (schemas.get(name) or {}).get("properties", {}).get("budget_tokens", {})
        assert "default" not in prop, (name, prop)
    print("PASS interactive-budget-no-implicit-default")


def check_settings_reopen(browser, token):
    ctx = browser.new_context(viewport={"width": 900, "height": 800})
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    page = ctx.new_page()
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    page.evaluate("window.openSettings && window.openSettings()")
    page.wait_for_timeout(700)
    page.locator("#set-account").click()
    page.wait_for_timeout(700)
    first = page.locator("#subpage-title").inner_text()
    page.locator("#subpage-back-btn").click()
    page.wait_for_timeout(700)
    page.locator("#set-account").click()
    page.wait_for_timeout(700)
    second = page.locator("#subpage-title").inner_text()
    assert first == second and first, (first, second)
    ctx.close()
    print("PASS settings-reopen-after-back")


def check_ui_regressions(browser, token):
    ctx = browser.new_context(viewport={"width": 900, "height": 800})
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    page = ctx.new_page()
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    for _ in range(3):
        page.evaluate("window.initMessages && window.initMessages()")
        page.wait_for_timeout(600)
    page.wait_for_timeout(1200)
    count = page.locator("#view-messages .pull-indicator").count()
    assert count == 1, "pull indicator duplicated: %s" % count
    print("PASS pull-refresh-single-indicator")

    page.evaluate("window.openMemoryManager && window.openMemoryManager()")
    page.wait_for_timeout(2500)
    memory_text = page.locator("#memory-list-container").inner_text()
    assert "加载失败" not in memory_text and "load failed" not in memory_text.lower(), memory_text[:120]
    print("PASS memory-manager-load")

    page.evaluate("window.closeSubpage && window.closeSubpage()")
    page.wait_for_timeout(600)
    page.evaluate("window.openMyDevices && window.openMyDevices()")
    page.wait_for_timeout(2500)
    rows = page.locator(".device-row")
    assert rows.count() > 0, "expected devices"
    assert page.locator(".device-delete-btn").count() == rows.count(), "device delete buttons missing"
    for i in range(rows.count()):
        text = rows.nth(i).inner_text()
        assert "在线" not in text and "离线" not in text, text
    print("PASS devices-delete-and-no-online-label")
    ctx.close()


def check_wisdom_layout(browser, token):
    ctx = browser.new_context(viewport={"width": 900, "height": 800})
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    page = ctx.new_page()
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    page.evaluate("window.openWisdomMap && window.openWisdomMap()")
    page.wait_for_timeout(4000)
    assert page.locator(".wisdom-facility-node").count() == 0
    info = page.evaluate("""() => {
      const ns = [...document.querySelectorAll('.wisdom-user-node')];
      return {n: ns.length, pos: ns.map(e => ({x: e.offsetLeft, y: e.offsetTop})),
              tf: document.getElementById('wisdom-world')?.style.transform || ''};
    }""")
    if info["n"]:
        xs = [p["x"] for p in info["pos"]]; ys = [p["y"] for p in info["pos"]]
        assert max(xs) - min(xs) > 300 or max(ys) - min(ys) > 300, (min(xs), max(xs), min(ys), max(ys))
        assert len({(p["x"], p["y"]) for p in info["pos"]}) > 1, "nodes overlap at one point"
    else:
        print("INFO wisdom-no-real-explorers-yet")
    before = info["tf"]
    page.locator("#wisdom-center-btn").click(force=True)
    page.wait_for_timeout(1000)
    after = page.evaluate("document.getElementById('wisdom-world')?.style.transform || ''")
    assert after, "center button produced no camera transform"
    if info["n"]:
        assert before != after, (before, after)
    print("PASS wisdom-sky-layout-and-center")
    ctx.close()


def check_base_home(browser, token):
    ctx = browser.new_context(viewport={"width": 900, "height": 900})
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    page = ctx.new_page()
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    page.evaluate("window.openWisdomMap && window.openWisdomMap()")
    page.wait_for_timeout(3500)
    page.locator("#map-yunchong-node").click()
    page.wait_for_timeout(1500)
    assert page.locator("#subpage-title").inner_text() == "基地"
    assert page.locator(".base-station").count() == 6
    assert page.locator(".base-bottom-nav button").count() == 4
    assert page.locator(".yc-task-card").count() == 0
    page.locator('.base-bottom-nav button[data-base-nav="characters"]').click()
    page.wait_for_timeout(1000)
    assert page.locator(".yc-char-card").count() == 14
    assert page.locator(".yc-char-meta").count() == 0
    assert "SSR" not in page.locator(".yc-character-grid").inner_text()
    print("PASS base-home-six-stations-no-tasks-and-roles-no-rarity")
    ctx.close()


def check_overlay_audit(browser, token):
    ctx = browser.new_context(viewport={"width": 900, "height": 800})
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    ctx.add_init_script("""
      window.SASESNative = {
        getAccessibilityStatus: () => '{"available":false}',
        requestFloatingOverlay: () => {},
        stopFloatingOverlay: () => {},
        isFloatingOverlayRunning: () => false,
        getFloatingOverlayStatus: () => JSON.stringify({
          started_at: 1767043200000, stopped_at: 1767043600000,
          sensitive_hidden_at: 1767043800000, running: false
        })
      };
    """)
    page = ctx.new_page()
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    page.evaluate("window.openSettings && window.openSettings()")
    page.wait_for_timeout(700)
    assert page.locator("#set-floating").count() == 0, "old overlay settings entry must be removed from Settings"
    page.evaluate("window.closeSubpage && window.closeSubpage()")
    page.wait_for_timeout(300)
    page.evaluate("window.openMobileControl && window.openMobileControl()")
    page.wait_for_timeout(1200)
    audit = page.locator("#mc-overlay-audit").inner_text()
    assert "最近启动" in audit and "最近停止" in audit and "最近敏感页隐藏" in audit, audit
    print("PASS overlay-audit-status")
    ctx.close()


def check_real_explorers(browser, token):
    ctx = browser.new_context(viewport={"width": 900, "height": 800})
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    page = ctx.new_page()
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    data = page.evaluate("""async () => {
      const t = localStorage.getItem('sases_token');
      const r = await fetch('/wisdom-space/explorers', {headers: {Authorization: 'Bearer ' + t}});
      return await r.json();
    }""")
    for item in data.get("explorers") or []:
        name = str(item.get("name") or "")
        assert "test" not in name.lower() and "qa" not in name.lower(), name
    print("PASS real-explorers-no-test-accounts")
    ctx.close()


def _mock_transfer_api(page):
    devices = [
        {"device_id": "mobile", "name": "我的手机", "device_type": "mobile", "online": True},
        {"device_id": "desktop", "name": "电脑", "device_type": "desktop", "online": True},
    ]
    posted = []
    commands = []
    def handler(route):
        req = route.request
        if "/transfer/messages" in req.url:
            if req.method == "POST":
                posted.append(json.loads(req.post_data or "{}"))
                body = {"status": "sent", "message": posted[-1]}
            else:
                body = {"messages": []}
        elif "/devices/controllers" in req.url:
            body = {"token": "ctl_test"}
        elif "/devices/commands" in req.url:
            if req.method == "POST":
                commands.append(json.loads(req.post_data or "{}"))
                body = {"ok": True}
            else:
                body = {"commands": []}
        elif req.method == "POST":
            body = {"ok": True}
        else:
            body = {"devices": devices}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
    page.route("**/devices**", handler)
    page.route("**/transfer/messages**", handler)
    return posted, commands


def check_device_direction(browser, token):
    for phone in (False, True):
        ctx = browser.new_context(viewport={"width": 900, "height": 800})
        ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
        if phone:
            ctx.add_init_script("window.SASESNative={getWhitelist:()=>JSON.stringify({devices:[{id:'mobile'}]})};")
        page = ctx.new_page()
        posted, commands = _mock_transfer_api(page)
        page.goto(BASE + "/static/transfer.html", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(1500)
        title = page.locator("#cmdTitle").inner_text()
        if phone:
            assert title == "让电脑执行", title
            assert "电脑" in page.locator("#cmdHelp").inner_text()
        else:
            assert title == "让手机执行", title
            assert "手机" in page.locator("#cmdHelp").inner_text()
        rows = page.locator(".device-row").all_inner_texts()
        assert rows and all("在线" not in x and "离线" not in x for x in rows), rows
        page.fill("#input", "ping-transfer")
        page.click("#send")
        page.wait_for_timeout(600)
        assert posted, "transfer message POST not made"
        sent = posted[-1]
        assert sent.get("source_device"), sent
        assert sent.get("target_device") == ("desktop" if phone else "mobile"), sent
        page.fill("#cmd", "只回复 PONG")
        page.click("#cmdbtn")
        page.wait_for_timeout(800)
        assert commands, "device command POST not made"
        cmd = commands[-1]
        payload = json.loads(cmd.get("content") or "{}")
        assert cmd.get("target_device") == ("desktop" if phone else "mobile"), cmd
        assert cmd.get("source_device"), cmd
        assert payload.get("action") == "agent.task" and payload.get("text") == "只回复 PONG", payload
        ctx.close()
    print("PASS device-direction-role-aware")


def check_mobile_agent_task(browser, token):
    ctx = browser.new_context(
        viewport={"width": 900, "height": 800},
        user_agent="Mozilla/5.0 (Linux; Android 13; Pixel) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36",
    )
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    ctx.add_init_script("window.SASESNative={getAccessibilityStatus:()=>'{\"available\":false}'};")
    page = ctx.new_page()
    state = {"claimed": False, "sent": None, "results": []}
    def handler(route):
        req = route.request
        url = req.url
        if "/messages/send" in url:
            state["sent"] = json.loads(req.post_data or "{}")
            body = {"assistant_reply": "PONG"}
        elif "/claim" in url:
            ok = not state["claimed"]
            state["claimed"] = True
            body = {"ok": ok}
        elif "/result" in url:
            state["results"].append(json.loads(req.post_data or "{}"))
            body = {"ok": True}
        elif "/devices/commands" in url:
            body = {"commands": [] if state["results"] else [{
                "id": 999, "controller_id": "ctl_probe",
                "content": json.dumps({"action": "agent.task", "text": "只回复 PONG"})
            }]}
        else:
            body = {}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
    page.route("**/devices/commands**", handler)
    page.route("**/messages/send**", handler)
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    for _ in range(12):
        page.wait_for_timeout(700)
        if state["results"]:
            break
    assert state["sent"] and "只回复 PONG" in state["sent"].get("content", ""), state
    assert state["results"], state
    payload = json.loads(state["results"][-1].get("result") or "{}")
    assert payload.get("ok") is True and payload.get("reply") == "PONG", payload
    print("PASS mobile-agent-task-executes")
    ctx.close()


def check_provider_ui(browser, token):
    ctx = browser.new_context(viewport={"width": 900, "height": 800})
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    page = ctx.new_page()
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    page.evaluate("window.openModelManagement && window.openModelManagement()")
    page.wait_for_timeout(1200)
    page.get_by_text("添加 API Key", exact=True).click()
    page.wait_for_timeout(600)
    values = page.locator("#api-provider-input option").evaluate_all("els => els.map(e => e.value)")
    for provider in ("deepseek", "openai", "claude", "zhipu", "qwen", "custom"):
        assert provider in values, (provider, values)
    print("PASS provider-options-six")
    ctx.close()


def check_ask(browser, token):
    ctx = browser.new_context(viewport={"width": 900, "height": 800})
    ctx.add_init_script("localStorage.setItem('sases_token', %s);" % json.dumps(token))
    page = ctx.new_page()
    posts = []
    page.route(
        "**/agent/questions/*/answer",
        lambda route: (
            posts.append(json.loads(route.request.post_data or "{}")),
            route.fulfill(status=200, content_type="application/json", body='{"resumed":true}'),
        ),
    )
    page.goto(BASE + "/static/app.html", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)

    page.evaluate(
        "window.dispatchEvent(new CustomEvent('sases_ask_user',{detail:{question:'single?',question_id:1,"
        "options:[{label:'A',value:'A'},{label:'B',value:'B'}]}}))"
    )
    page.wait_for_selector("#sases-ask-composer", state="attached", timeout=10000)
    assert "1.A" in page.locator("#sases-ask-composer").inner_text()
    page.keyboard.press("1")
    page.wait_for_timeout(800)
    assert page.locator("#sases-ask-composer").count() == 0
    assert posts and posts[-1].get("answer") == "A"
    print("PASS ask-single-1/2")

    page.evaluate(
        "window.dispatchEvent(new CustomEvent('sases_ask_user',{detail:{question_id:2,questions:["
        "{question:'第一题？',options:[{label:'A',value:'A'},{label:'B',value:'B'}]},"
        "{question:'第二题？',options:[{label:'C',value:'C'},{label:'D',value:'D'}]}]}}))"
    )
    page.wait_for_selector("#sases-ask-composer", state="attached", timeout=10000)
    assert "1/2" in page.locator("#sases-ask-composer").inner_text()
    page.keyboard.press("1")
    page.wait_for_timeout(500)
    assert "2/2" in page.locator("#sases-ask-composer").inner_text()
    page.keyboard.press("2")
    page.wait_for_timeout(800)
    assert page.locator("#sases-ask-composer").count() == 0
    answers = json.loads(posts[-1].get("answer") or "[]")
    assert answers == [
        {"question": "第一题？", "answer": "A"},
        {"question": "第二题？", "answer": "D"},
    ], answers
    print("PASS ask-multi-sequential")
    ctx.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
        check_login(browser)
        check_budget_contract()
        _tok = create_access_token(900028)
        check_settings_reopen(browser, _tok)
        check_ui_regressions(browser, _tok)
        check_wisdom_layout(browser, _tok)
        check_base_home(browser, _tok)
        check_overlay_audit(browser, _tok)
        check_real_explorers(browser, _tok)
        check_device_direction(browser, _tok)
        check_mobile_agent_task(browser, _tok)
        check_provider_ui(browser, _tok)
        check_ask(browser, _tok)
        browser.close()
    print("REGRESSION_OK")


if __name__ == "__main__":
    sys.exit(main())
