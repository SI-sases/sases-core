from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "static"


def test_login_has_desktop_and_mobile_entries():
    text = (ROOT / "login.html").read_text(encoding="utf-8")
    assert "/static/app.html" in text
    assert "localStorage" in text and "sessionStorage" in text


def test_app_html_uses_built_bundle():
    text = (ROOT / "app.html").read_text(encoding="utf-8")
    assert "dist/app.min.js" in text


def test_index_uses_current_bundle_and_auth_redirect():
    text = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "dist/app.min.js" in text
    assert "dist/app.v2.min.js" not in text
    assert "login.html" in text and "sases_token" in text


def test_index_v2_uses_current_bundle():
    text = (ROOT / "index_v2.html").read_text(encoding="utf-8")
    assert "dist/app.min.js" in text
    assert "dist/app.v2.min.js" not in text


def test_mobile_transfer_is_extracted():
    shell = (ROOT / "app_shell.html").read_text(encoding="utf-8")
    assert "mobile_transfer.js" in shell
    assert (ROOT / "modules" / "mobile_transfer.js").exists()


def test_friends_page_is_extracted():
    page = (ROOT / "friends.html").read_text(encoding="utf-8")
    assert "mobile_friends.js" in page
    assert (ROOT / "modules" / "mobile_friends.js").exists()


def test_groups_page_is_extracted():
    page = (ROOT / "groups.html").read_text(encoding="utf-8")
    assert "mobile_groups.js" in page
    assert (ROOT / "modules" / "mobile_groups.js").exists()


def test_mobile_conversations_are_extracted():
    shell = (ROOT / "app_shell.html").read_text(encoding="utf-8")
    assert "mobile_messages.js" in shell
    assert (ROOT / "modules" / "mobile_messages.js").exists()


def test_capability_settings_stay_in_app_modal():
    page = (ROOT / "app.html").read_text(encoding="utf-8")
    assert "cap-modal" in page
    assert "openCapabilitySettings" in page
    assert "capabilities.html?embed=1" in page


def test_index_capability_settings_stay_in_app():
    page = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "cap-modal" in page
    assert "openCapabilitySettings" in page
    assert "location.href='/static/capabilities.html'" not in page


def test_personality_capsule_is_wired():
    main = (ROOT / "modules" / "main.js").read_text(encoding="utf-8")
    pill = (ROOT / "modules" / "api_pill.js").read_text(encoding="utf-8")
    assert "api_pill.js" in main
    assert "personality-pill" in pill
    assert "openPersonalityPanel" in pill


def test_sync_status_is_not_a_global_button():
    shell = (ROOT / "app.html").read_text(encoding="utf-8")
    sw = (ROOT / "service-worker.js").read_text(encoding="utf-8")
    script = (ROOT / "sync_status.js").read_text(encoding="utf-8")
    assert "sync_status.js" not in shell
    assert "sync_status.js" not in sw
    assert "sases-sync-status-btn" not in script
    assert "document.createElement('button')" not in script


def test_remote_api_key_notice_is_not_local_only():
    zh = (ROOT / "modules" / "i18n_zh.js").read_text(encoding="utf-8")
    en = (ROOT / "modules" / "i18n_en.js").read_text(encoding="utf-8")
    assert "所有 API Key 均加密存储于本地设备" not in zh
    assert "所连接的 SASES 服务器" in zh
    assert "All API Keys are encrypted and stored locally" not in en
    assert "connected SASES server" in en
