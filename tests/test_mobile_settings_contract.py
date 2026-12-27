from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SETTINGS_SOURCE = (ROOT / "static" / "modules" / "me_settings.js").read_text(encoding="utf-8")


def test_settings_about_and_critical_handlers_are_present():
    for element_id in ("set-about", "set-logout", "set-restart"):
        assert f'id="{element_id}"' in SETTINGS_SOURCE
    assert "document.getElementById('set-about').onclick" not in SETTINGS_SOURCE
    assert "AGPL-3.0-only" in SETTINGS_SOURCE
    assert "github.com/SI-sases/sases" not in SETTINGS_SOURCE
    assert "window.openMyDevices" in SETTINGS_SOURCE


def test_notification_toggles_are_persisted_locally():
    for key in (
        "sases_notify_new_message",
        "sases_notify_agent_dynamic",
        "sases_notify_credit_change",
        "sases_notify_bounty_task",
    ):
        assert key in SETTINGS_SOURCE
