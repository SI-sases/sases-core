import uuid

from core.db import db_cursor, init_db
from core.services import model_service


def _create_temp_user() -> int:
    uid = 990000 + uuid.uuid4().int % 9000
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO users(id,username,password_hash) VALUES(?,?,?)",
            (uid, "tombstone-" + uuid.uuid4().hex[:8], "x"),
        )
    return uid


def test_account_model_delete_tombstone_blocks_resurrection():
    init_db()
    uid = _create_temp_user()
    mid = model_service.create_api_key_model(
        uid, "tombstone-model", "deepseek", "sk-test-tombstone"
    )
    try:
        assert model_service.delete_model(uid, mid)["deleted"] is True
        assert model_service.is_account_model_deleted(uid, mid) is True
        deleted = model_service.list_account_deletions(uid)
        assert any(item["model_id"] == mid for item in deleted)

        stale = {
            "id": mid, "name": "tombstone-model", "provider": "deepseek",
            "api_key": "sk-test-tombstone", "model_type": "api",
        }
        result = model_service.import_account_models(uid, [stale])
        assert result["imported"] == 0
        assert result["skipped"] >= 1
        assert model_service.is_account_model_deleted(uid, mid) is True
    finally:
        with db_cursor(commit=True) as cur:
            cur.execute("DELETE FROM account_model_tombstones WHERE user_id=?", (uid,))
            cur.execute("DELETE FROM model_configs WHERE user_id=?", (uid,))
            cur.execute("DELETE FROM users WHERE id=?", (uid,))


def test_remote_delete_tombstone_records_even_when_model_absent():
    init_db()
    uid = _create_temp_user()
    mid = "sases_api_" + uuid.uuid4().hex[:8]
    try:
        applied = model_service.import_account_deletions(uid, [mid])
        assert applied == 1
        assert model_service.is_account_model_deleted(uid, mid) is True
    finally:
        with db_cursor(commit=True) as cur:
            cur.execute("DELETE FROM account_model_tombstones WHERE user_id=?", (uid,))
            cur.execute("DELETE FROM users WHERE id=?", (uid,))
