import json
import os
import sys

# Run on remote B. It uses the existing SASES JWT helper, so no password is
# stored in this test script.
sys.path.insert(0, r"D:\sases")
from core.security import create_access_token  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

BASE = os.environ.get("SASES_BASE_URL", "http://127.0.0.1:8001")
EDGE = os.environ.get("SASES_EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
TOKEN = create_access_token(1)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True, args=["--disable-gpu"])
        context = browser.new_context(viewport={"width": 1400, "height": 950})
        page = context.new_page()
        page.goto(BASE + "/static/login.html", wait_until="commit", timeout=60000)
        page.evaluate(
            """({token}) => {
                localStorage.setItem('sases_token', token);
                localStorage.setItem('sases_user_id', '1');
            }""",
            {"token": TOKEN},
        )
        page.goto(BASE + "/static/index.html", wait_until="commit", timeout=60000)
        page.wait_for_timeout(2500)
        page.get_by_text("我的", exact=True).last.click()
        page.wait_for_timeout(1200)
        page.get_by_text("模型管理", exact=True).last.click()
        page.wait_for_timeout(2000)

        buttons = page.locator(".test-model-btn")
        count = buttons.count()
        if not count:
            raise RuntimeError("no .test-model-btn found")
        first = buttons.first
        model_id = first.get_attribute("data-model-id") or ""
        with page.expect_dialog(timeout=180000) as dialog_info:
            first.click()
        dialog = dialog_info.value
        alert_text = dialog.message
        dialog.accept()
        page.wait_for_timeout(1000)

        # Select the local model as the primary agent through the same
        # authenticated frontend session.
        primary_res = page.evaluate(
            """async ({modelId, token}) => {
                const r = await fetch('/agents/' + encodeURIComponent(modelId) + '/primary', {
                    method: 'POST',
                    headers: {Authorization: 'Bearer ' + token}
                });
                return {status: r.status, text: await r.text()};
            }""",
            {"modelId": model_id, "token": TOKEN},
        )
        page.wait_for_timeout(1000)

        # The default /agent/chat path must now select the primary local model.
        chat_res = page.evaluate(
            """async ({token}) => {
                const r = await fetch('/agent/chat', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + token},
                    body: JSON.stringify({query: '只回复OK'})
                });
                return {status: r.status, text: await r.text()};
            }""",
            {"token": TOKEN},
        )
        page.screenshot(path=r"D:\sases-gpu\local_model_ui_test.png", full_page=True)
        print(json.dumps({
            "model_id": model_id,
            "test_alert": alert_text,
            "primary": primary_res,
            "default_chat": chat_res,
        }, ensure_ascii=False))
        browser.close()


if __name__ == "__main__":
    main()



