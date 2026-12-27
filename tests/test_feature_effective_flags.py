import core.db as db
from core.services import feature_flag_service


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db._INIT_DONE = False
    db.init_db()
    feature_flag_service.ensure_schema()
    with db.db_cursor(commit=True) as cur:
        cur.execute("UPDATE feature_flags SET enabled=0")
    return feature_flag_service


def test_effective_flags_all_open_when_cdk_not_enforced(tmp_path, monkeypatch):
    service = _setup(tmp_path, monkeypatch)
    monkeypatch.delenv("SASES_CDK_ENFORCE", raising=False)
    flags = service.effective_flags()
    assert flags == {name: True for name in service.DEFAULTS}
    # The stored future-rollout flags are left untouched for a later CDK rollout.
    assert all(value is False for value in service.all_flags().values())


def test_effective_flags_follow_stored_flags_when_cdk_enforced(tmp_path, monkeypatch):
    service = _setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SASES_CDK_ENFORCE", "1")
    with db.db_cursor(commit=True) as cur:
        cur.execute("UPDATE feature_flags SET enabled=1 WHERE name='node_editor'")
    flags = service.effective_flags()
    assert flags["node_editor"] is True
    assert flags["merchant_nodes"] is False
    assert flags["marketplace"] is False
    assert flags["credit_redeem"] is False
