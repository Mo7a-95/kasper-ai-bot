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


def test_invalid_role_is_rejected(tmp_path):
    db = str(tmp_path / "bot.sqlite3")
    storage.init_db(db)
    try:
        storage.save_message(1, "system", "not allowed", db)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid role should raise ValueError")
