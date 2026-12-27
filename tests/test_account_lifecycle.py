import sqlite3

import core.db as db
from core.services import account_lifecycle_service


def _schema(path, conversation=False):
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT, sases_id TEXT);
        CREATE TABLE user_devices(user_id INTEGER, device_id TEXT);
        CREATE TABLE sync_changes(account_id INTEGER, entity_id TEXT);
        CREATE TABLE sync_entities(account_id INTEGER, entity_id TEXT);
        CREATE TABLE sync_cursors(account_id INTEGER, device_id TEXT);
        CREATE TABLE feature_flags(user_id INTEGER, name TEXT);
        CREATE TABLE node_graphs(owner_sases_id TEXT, graph_uid TEXT);
        CREATE TABLE model_configs(user_id INTEGER, id TEXT);
    """)
    if conversation:
        con.execute("CREATE TABLE conversations(user_id INTEGER, id INTEGER)")
        con.execute("INSERT INTO conversations VALUES(10, 1)")
    con.commit()
    con.close()


def test_empty_account_is_deleted_with_auxiliary_records(tmp_path, monkeypatch):
    path = str(tmp_path / "account_delete.db")
    _schema(path)
    con = sqlite3.connect(path)
    con.execute("INSERT INTO users VALUES(9,'empty_user','sases_empty01')")
    con.execute("INSERT INTO user_devices VALUES(9,'node-x')")
    con.execute("INSERT INTO sync_changes VALUES(9,'x')")
    con.execute("INSERT INTO sync_entities VALUES(9,'x')")
    con.execute("INSERT INTO sync_cursors VALUES(9,'node-x')")
    con.execute("INSERT INTO feature_flags VALUES(9,'node_editor')")
    con.commit()
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    result = account_lifecycle_service.delete_empty_account_by_user_id(9)
    assert result["deleted"] is True
    con = sqlite3.connect(path)
    assert con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    for table in ("user_devices", "sync_changes", "sync_entities", "sync_cursors", "feature_flags"):
        assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    con.close()


def test_full_account_deletes_personal_content(tmp_path, monkeypatch):
    path = str(tmp_path / "account_full.db")
    _schema(path, conversation=True)
    con = sqlite3.connect(path)
    con.execute("INSERT INTO users VALUES(11,'full_user','sases_full01')")
    con.execute("INSERT INTO conversations(user_id,id) VALUES(11, 101)")
    con.execute("INSERT INTO node_graphs VALUES('sases_full01','g1')")
    con.execute("INSERT INTO model_configs VALUES(11,'m1')")
    con.execute("INSERT INTO user_devices VALUES(11,'node-x')")
    con.commit()
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    result = account_lifecycle_service.delete_account_by_user_id(11)
    assert result["full"] is True
    con = sqlite3.connect(path)
    for table in ("node_graphs", "model_configs", "user_devices"):
        assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM users WHERE id=11").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM conversations WHERE user_id=11").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM conversations WHERE user_id=10").fetchone()[0] == 1
    con.close()


def test_full_account_retains_protected_finance(tmp_path, monkeypatch):
    path = str(tmp_path / "account_full_finance.db")
    _schema(path, conversation=True)
    con = sqlite3.connect(path)
    con.execute("INSERT INTO users VALUES(12,'finance_user','sases_fin01')")
    con.execute("CREATE TABLE source_credit_ledger(id INTEGER, user_id INTEGER, amount REAL)")
    con.execute("INSERT INTO source_credit_ledger VALUES(1,12,5)")
    con.commit()
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    result = account_lifecycle_service.delete_account_by_user_id(12)
    assert result["retained"] is True
    assert result["retention_reason"] == "source_credit_ledger"
    con = sqlite3.connect(path)
    row = con.execute("SELECT username,deleted_at FROM users WHERE id=12").fetchone()
    assert row[0] == "deleted_12"
    assert row[1]
    assert con.execute("SELECT COUNT(*) FROM source_credit_ledger WHERE user_id=12").fetchone()[0] == 1
    con.close()


def test_attachment_file_cleanup_blocks_path_traversal(tmp_path):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    owned = uploads / "owned.txt"
    owned.write_text("private", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    result = account_lifecycle_service.delete_owned_attachment_files(
        ["owned.txt", "../outside.txt"], str(uploads)
    )
    assert result["removed"] == ["owned.txt"]
    assert not owned.exists()
    assert outside.exists()
    assert result["errors"]


def test_pending_peer_delete_is_retried(tmp_path, monkeypatch):
    path = str(tmp_path / "account_delete_outbox.db")
    _schema(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("HIVE_TOKEN", "hive-test")
    n = account_lifecycle_service.record_pending_deletes("sases_pending", [
        {"peer": "http://peer-a:8001", "status": 404, "ok": False, "detail": "Not Found"},
    ])
    assert n == 1

    calls = []

    class _Response:
        status_code = 200
        text = '{"ok":true}'

    def fake_post(url, headers=None, json=None, trust_env=None, timeout=None):
        calls.append((url, headers, json))
        return _Response()

    monkeypatch.setattr(account_lifecycle_service.httpx, "post", fake_post)
    result = account_lifecycle_service.retry_pending_deletes()
    assert result["deleted"] == 1
    assert calls[0][0] == "http://peer-a:8001/hive/account/delete"
    assert calls[0][1]["X-SASES-Hive-Token"] == "hive-test"
    con = sqlite3.connect(path)
    assert con.execute("SELECT status FROM account_delete_outbox").fetchone()[0] == "deleted"
    con.close()


def test_account_with_business_data_is_refused(tmp_path, monkeypatch):
    path = str(tmp_path / "account_delete_busy.db")
    _schema(path, conversation=True)
    con = sqlite3.connect(path)
    con.execute("INSERT INTO users VALUES(10,'busy_user','sases_busy01')")
    con.commit()
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    try:
        account_lifecycle_service.delete_empty_account_by_user_id(10)
    except ValueError as exc:
        assert "business data" in str(exc)
    else:
        raise AssertionError("non-empty account was deleted")
