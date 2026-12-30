"""YunChong task accept must be safe for stale maps and double clicks."""
from core.services import yunchong_service


def _task(status, owner=7):
    return {
        "id": 42,
        "owner_user_id": owner,
        "status": status,
        "distance_meters": 40,
        "energy_cost": 5,
        "title": "test task",
    }


def test_in_progress_task_resumes_without_charging(monkeypatch):
    monkeypatch.setattr(yunchong_service, "get_task", lambda task_id: _task("in_progress"))
    monkeypatch.setattr(
        yunchong_service,
        "has_active_radar",
        lambda user_id: (_ for _ in ()).throw(AssertionError("radar must not be checked")),
    )

    result = yunchong_service.accept_task(42, 7)

    assert result["success"] is True
    assert result["status"] == "in_progress"
    assert result["already_accepted"] is True
    assert result["energy_cost"] == 0


def test_expired_task_returns_explicit_reason(monkeypatch):
    monkeypatch.setattr(yunchong_service, "get_task", lambda task_id: _task("expired"))

    result = yunchong_service.accept_task(42, 7)

    assert result["success"] is False
    assert "expired" in result["message"]


def test_other_users_task_is_rejected(monkeypatch):
    monkeypatch.setattr(yunchong_service, "get_task", lambda task_id: _task("available", owner=99))

    result = yunchong_service.accept_task(42, 7)

    assert result["success"] is False
    assert "无权" in result["message"]
