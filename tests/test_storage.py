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
    assert storage.get_stats(db) == (1, 2)
    storage.save_user(123, "tester2", "Updated", db)
    assert storage.get_stats(db) == (1, 2)
    storage.clear_memory(123, db)
    assert storage.get_history(123, path=db) == []
    assert storage.get_stats(db) == (1, 0)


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

    assert storage.get_stats(db) == (0, 240)
    for worker in range(8):
        assert storage.get_message_count(worker, db) == 30
        assert len(storage.get_history(worker, limit=50, path=db)) == 30


def test_zero_history_limit_returns_empty(tmp_path):
    db = str(tmp_path / "bot.sqlite3")
    storage.init_db(db)
    storage.save_message(5, "user", "hello", db)
    assert storage.get_history(5, limit=0, path=db) == []
