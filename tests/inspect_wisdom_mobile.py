import json
import os
from core.security import create_access_token
from playwright.sync_api import sync_playwright

BASE = os.environ.get("SASES_INSPECT_BASE", "http://127.0.0.1:8001")
TOKEN = os.environ.get("SASES_INSPECT_TOKEN") or create_access_token(1)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def geom(page):
    return page.evaluate("""() => {
      const rect = (el) => {
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
                cx: Math.round(r.x + r.width / 2), cy: Math.round(r.y + r.height / 2)};
      };
      const user = document.querySelector('.map-user');
      const canvas = document.querySelector('#map-canvas');
      const world = document.querySelector('#wisdom-world');
      const taskNodes = Array.from(document.querySelectorAll('.map-node')).slice(0, 8);
      const sceneNodes = Array.from(document.querySelectorAll('.wisdom-scene-object')).slice(0, 8);
      return {
        mobile: !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches),
        viewport: {w: window.innerWidth, h: window.innerHeight},
        subpage: rect(document.querySelector('#subpage-content')),
        map: rect(document.querySelector('.wisdom-map')),
        canvas: rect(canvas),
        world: {rect: rect(world), transform: world ? getComputedStyle(world).transform : ''},
        user: user ? {
          rect: rect(user),
          offsetLeft: user.offsetLeft, offsetTop: user.offsetTop,
          offsetWidth: user.offsetWidth, offsetHeight: user.offsetHeight
        } : null,
        tasks: taskNodes.map((el) => ({rect: rect(el), text: (el.innerText || '').slice(0, 30)})),
        scenes: sceneNodes.map((el) => ({rect: rect(el), text: (el.innerText || '').slice(0, 30)})),
        centerBtn: rect(document.querySelector('#wisdom-center-btn'))
      };
    }""")


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844}, device_scale_factor=1,
        is_mobile=True, has_touch=True, ignore_https_errors=True
    )
    ctx.add_init_script(
        "localStorage.setItem('sases_token', %s);"
        "localStorage.setItem('sases_username','user1');"
        "localStorage.setItem('sases_user_id','1');" % json.dumps(TOKEN)
    )
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(BASE + "/static/app.html#wisdom", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector(".wisdom-map", timeout=30000)
    page.wait_for_timeout(1800)
    before = geom(page)
    page.screenshot(path=r"D:\SASES-Tasks\wisdom-mobile-before.png")
    page.mouse.move(300, 300)
    page.mouse.down()
    page.mouse.move(250, 300, steps=5)
    page.mouse.up()
    page.wait_for_timeout(500)
    panned = geom(page)
    page.click("#wisdom-center-btn")
    page.wait_for_timeout(800)
    after = geom(page)
    page.screenshot(path=r"D:\SASES-Tasks\wisdom-mobile-after-center.png")
    print("BEFORE", json.dumps(before, ensure_ascii=True)[:5000])
    print("PANNED", json.dumps(panned, ensure_ascii=True)[:1200])
    print("AFTER", json.dumps(after, ensure_ascii=True)[:5000])
    print("ERRORS", json.dumps(errors[:10], ensure_ascii=True))
    browser.close()
