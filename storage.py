"""Small, process-safe SQLite storage layer for the Telegram bot.

Each operation owns its connection; no cursor/connection is shared across async
handlers. Call these synchronous functions with asyncio.to_thread from handlers.
"""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DEFAULT_PATH = os.getenv("DATABASE_PATH", "memory.db")
MAX_MEMORY = 20


@contextmanager
def _connection(path=DEFAULT_PATH):
    path = str(Path(path).expanduser())
    Path(path).resolve().parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    try:
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA synchronous=NORMAL")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(path=DEFAULT_PATH):
    with _connection(path) as conn:
        # WAL is persistent for the database and should be enabled once during
        # initialization, not renegotiated by every concurrent operation.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""CREATE TABLE IF NOT EXISTS conversations(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            join_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_conversations_user_id_id ON conversations(user_id, id)")


def save_user(user_id, username=None, first_name=None, path=DEFAULT_PATH):
    with _connection(path) as conn:
        conn.execute("""INSERT INTO users(user_id, username, first_name)
            VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET
            username=excluded.username, first_name=excluded.first_name""",
            (user_id, username, first_name))


def save_message(user_id, role, content, path=DEFAULT_PATH):
    if role not in {"user", "assistant"}:
        raise ValueError("Unsupported conversation role")
    if not isinstance(content, str):
        raise TypeError("Message content must be text")
    with _connection(path) as conn:
        conn.execute("INSERT INTO conversations(user_id, role, content) VALUES (?, ?, ?)",
                     (user_id, role, content))


def get_history(user_id, limit=MAX_MEMORY, path=DEFAULT_PATH):
    if limit < 1:
        return []
    with _connection(path) as conn:
        rows = conn.execute("""SELECT role, content FROM conversations
            WHERE user_id=? ORDER BY rowid DESC LIMIT ?""", (user_id, limit)).fetchall()
    rows.reverse()
    return [{"role": role, "content": content} for role, content in rows]


def clear_memory(user_id, path=DEFAULT_PATH):
    with _connection(path) as conn:
        conn.execute("DELETE FROM conversations WHERE user_id=?", (user_id,))


def get_stats(path=DEFAULT_PATH):
    with _connection(path) as conn:
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        messages = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    return users, messages


def get_message_count(user_id, path=DEFAULT_PATH):
    with _connection(path) as conn:
        return conn.execute("SELECT COUNT(*) FROM conversations WHERE user_id=?",
                            (user_id,)).fetchone()[0]
