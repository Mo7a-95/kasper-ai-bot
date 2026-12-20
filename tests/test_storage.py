from concurrent.futures import ThreadPoolExecutor

import pytest

import storage


def test_user_and_message_lifecycle(tmp_path):
    db = str(tmp_path / "nested" / "bot.sqlite3")
    storage.init_db(db)
    storage.save_user(123, "tester", "Test", db)
    storage.save_message(123, "user", "hello", db)
    storage.save_message(123, "assistant", "hi", db)
    assert storage.get_history(123, path=db) == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]
    assert storage.get_message_count(123, db) == 2
    assert storage.get_stats(db)["users"] == 1
    assert storage.get_stats(db)["messages"] == 2
    storage.save_user(123, "tester2", "Updated", db)
    assert storage.get_stats(db)["users"] == 1
    assert storage.get_stats(db)["messages"] == 2
    storage.clear_memory(123, db)
    assert storage.get_history(123, path=db) == []
    assert storage.get_stats(db)["users"] == 1
    assert storage.get_stats(db)["messages"] == 0


def test_history_is_limited_and_ordered(tmp_path):
    db = str(tmp_path / "bot.sqlite3")
    storage.init_db(db)
    for i in range(25):
        storage.save_message(5, "user", str(i), db)
    history = storage.get_history(5, limit=3, path=db)
    assert [item["content"] for item in history] == ["22", "23", "24"]


def test_invalid_role_and_content_are_rejected(tmp_path):
    db = str(tmp_path / "bot.sqlite3")
    storage.init_db(db)
    with pytest.raises(ValueError):
        storage.save_message(1, "system", "not allowed", db)
    with pytest.raises(TypeError):
        storage.save_message(1, "user", None, db)


def test_concurrent_writes_are_not_lost(tmp_path):
    db = str(tmp_path / "concurrent.sqlite3")
    storage.init_db(db)

    def write_batch(worker):
        for item in range(30):
            storage.save_message(worker, "user", f"{worker}:{item}", db)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write_batch, range(8)))

    assert storage.get_stats(db)["messages"] == 240
    for worker in range(8):
        assert storage.get_message_count(worker, db) == 30
        assert len(storage.get_history(worker, limit=50, path=db)) == 30


def test_zero_history_limit_returns_empty(tmp_path):
    db = str(tmp_path / "bot.sqlite3")
    storage.init_db(db)
    storage.save_message(5, "user", "hello", db)
    assert storage.get_history(5, limit=0, path=db) == []


def test_credit_ledger_idempotency_and_no_negative_balance(tmp_path):
    db = str(tmp_path / "credits.sqlite3")
    storage.init_db(db)
    first = storage.apply_credit(7, 20, "grant:one", path=db)
    duplicate = storage.apply_credit(7, 20, "grant:one", path=db)
    assert first == {"balance": 20, "applied": True}
    assert duplicate == {"balance": 20, "applied": False}
    assert storage.get_balance(7, db) == 20
    with pytest.raises(ValueError):
        storage.spend_credits(7, 21, "spend:too-much", path=db)
    assert storage.get_balance(7, db) == 20


def test_activation_key_is_single_use_and_creates_subscription(tmp_path):
    db = str(tmp_path / "activation.sqlite3")
    storage.init_db(db)
    key = storage.create_activation_keys(1, 100, 30, "PRO", 99, db)[0]
    result = storage.redeem_activation_key(42, key, db)
    assert result["credits_added"] == 100
    assert result["balance"] == 100
    assert result["plan_code"] == "PRO"
    assert result["expires_at"] is not None
    with pytest.raises(ValueError):
        storage.redeem_activation_key(43, key, db)
    assert storage.get_balance(43, db) == 0
    assert len(storage.list_subscriptions(42, db)) == 1


def test_credit_spend_is_idempotent(tmp_path):
    db = str(tmp_path / "spend.sqlite3")
    storage.init_db(db)
    storage.apply_credit(5, 10, "grant:spend-test", path=db)
    first = storage.spend_credits(5, 3, "usage:request-1", path=db)
    second = storage.spend_credits(5, 3, "usage:request-1", path=db)
    assert first == {"balance": 7, "applied": True}
    assert second == {"balance": 7, "applied": False}
    assert storage.get_balance(5, db) == 7


def test_activation_key_concurrent_redemption_only_once(tmp_path):
    db = str(tmp_path / "race.sqlite3")
    storage.init_db(db)
    key = storage.create_activation_keys(1, 50, 0, "STARTER", 1, db)[0]
    def redeem(user_id):
        try:
            return storage.redeem_activation_key(user_id, key, db)
        except ValueError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(redeem, [10, 11]))
    assert sum(result is not None for result in results) == 1
    assert storage.get_balance(10, db) + storage.get_balance(11, db) == 50


def test_usage_telemetry_summary_and_service_breakdown(tmp_path):
    db = str(tmp_path / "usage.sqlite3")
    storage.init_db(db)
    storage.record_usage(1, "chat", 1, True, 120, db)
    storage.record_usage(1, "image", 10, False, 900, db)
    summary = storage.get_usage_summary(24, db)
    assert summary == {
        "requests": 2, "successful": 1, "failed": 1,
        "credits": 1, "avg_latency_ms": 510,
    }
    by_service = storage.get_usage_by_service(24, db)
    assert {row["service"]: row["requests"] for row in by_service} == {
        "chat": 1, "image": 1,
    }
