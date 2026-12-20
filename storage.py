"""SQLite persistence for users, chat history, credits, activation keys and subscriptions."""
import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_PATH = os.getenv("DATABASE_PATH", "memory.db")
MAX_MEMORY = 20


@contextmanager
def _connection(path=DEFAULT_PATH):
    path = str(Path(path).expanduser())
    Path(path).resolve().parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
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
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""CREATE TABLE IF NOT EXISTS conversations(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            role TEXT NOT NULL, content TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            join_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_conversations_user_id_id ON conversations(user_id, id)")
        conn.execute("""CREATE TABLE IF NOT EXISTS wallets(
            user_id INTEGER PRIMARY KEY, balance INTEGER NOT NULL DEFAULT 0 CHECK(balance >= 0),
            updated_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS credit_ledger(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            delta INTEGER NOT NULL, balance_after INTEGER NOT NULL,
            kind TEXT NOT NULL, reference TEXT NOT NULL UNIQUE,
            note TEXT, created_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS activation_keys(
            key_hash TEXT PRIMARY KEY, plan_code TEXT NOT NULL, credits INTEGER NOT NULL CHECK(credits >= 0),
            duration_days INTEGER NOT NULL DEFAULT 0 CHECK(duration_days >= 0),
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','redeemed','revoked')),
            created_by INTEGER NOT NULL, created_at TEXT NOT NULL,
            redeemed_by INTEGER, redeemed_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS subscriptions(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            plan_code TEXT NOT NULL, starts_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active', source TEXT NOT NULL,
            UNIQUE(user_id, plan_code, starts_at))""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_subscriptions_user_status ON subscriptions(user_id, status, expires_at)")
        conn.execute("""CREATE TABLE IF NOT EXISTS usage_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, service TEXT NOT NULL,
            credits INTEGER NOT NULL, success INTEGER NOT NULL, latency_ms INTEGER NOT NULL, created_at TEXT NOT NULL)""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_events_created ON usage_events(created_at)")


def save_user(user_id, username=None, first_name=None, path=DEFAULT_PATH):
    with _connection(path) as conn:
        conn.execute("""INSERT INTO users(user_id, username, first_name) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name""",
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
    return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]


def clear_memory(user_id, path=DEFAULT_PATH):
    with _connection(path) as conn:
        conn.execute("DELETE FROM conversations WHERE user_id=?", (user_id,))


def get_stats(path=DEFAULT_PATH):
    with _connection(path) as conn:
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        messages = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        wallets = conn.execute("SELECT COUNT(*) FROM wallets").fetchone()[0]
        credits = conn.execute("SELECT COALESCE(SUM(balance),0) FROM wallets").fetchone()[0]
        active = conn.execute("""SELECT COUNT(*) FROM subscriptions
            WHERE status='active' AND expires_at>?""", (_now(),)).fetchone()[0]
    return {"users": users, "messages": messages, "wallets": wallets,
            "credits_outstanding": credits, "active_subscriptions": active}


def get_message_count(user_id, path=DEFAULT_PATH):
    with _connection(path) as conn:
        return conn.execute("SELECT COUNT(*) FROM conversations WHERE user_id=?", (user_id,)).fetchone()[0]


def _now():
    return datetime.now(timezone.utc).isoformat()


def _key_hash(code):
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def get_balance(user_id, path=DEFAULT_PATH):
    with _connection(path) as conn:
        row = conn.execute("SELECT balance FROM wallets WHERE user_id=?", (user_id,)).fetchone()
        return int(row["balance"]) if row else 0


def apply_credit(user_id, delta, reference, kind="admin_adjustment", note="", path=DEFAULT_PATH):
    if not isinstance(delta, int) or delta == 0:
        raise ValueError("Credit delta must be a non-zero integer")
    if not reference or len(reference) > 200:
        raise ValueError("A valid idempotency reference is required")
    with _connection(path) as conn:
        prior = conn.execute("SELECT balance_after FROM credit_ledger WHERE reference=?", (reference,)).fetchone()
        if prior:
            return {"balance": int(prior["balance_after"]), "applied": False}
        conn.execute("INSERT OR IGNORE INTO wallets(user_id,balance,updated_at) VALUES (?,0,?)",
                     (user_id, _now()))
        row = conn.execute("SELECT balance FROM wallets WHERE user_id=?", (user_id,)).fetchone()
        balance = int(row["balance"])
        new_balance = balance + delta
        if new_balance < 0:
            raise ValueError("Insufficient credits")
        conn.execute("UPDATE wallets SET balance=?,updated_at=? WHERE user_id=?",
                     (new_balance, _now(), user_id))
        conn.execute("""INSERT INTO credit_ledger(user_id,delta,balance_after,kind,reference,note,created_at)
            VALUES (?,?,?,?,?,?,?)""", (user_id, delta, new_balance, kind, reference, note, _now()))
        return {"balance": new_balance, "applied": True}


def spend_credits(user_id, amount, reference, kind="usage", note="", path=DEFAULT_PATH):
    if not isinstance(amount, int) or amount <= 0:
        raise ValueError("Spend amount must be a positive integer")
    return apply_credit(user_id, -amount, reference, kind, note, path)


def list_ledger(user_id, limit=10, path=DEFAULT_PATH):
    with _connection(path) as conn:
        rows = conn.execute("""SELECT delta,balance_after,kind,reference,note,created_at
            FROM credit_ledger WHERE user_id=? ORDER BY id DESC LIMIT ?""", (user_id, limit)).fetchall()
        return [dict(row) for row in rows]


def create_activation_keys(count, credits, duration_days, plan_code, created_by, path=DEFAULT_PATH):
    if not 1 <= count <= 50 or credits < 0 or duration_days < 0:
        raise ValueError("Invalid key parameters")
    keys = []
    with _connection(path) as conn:
        for _ in range(count):
            code = "KASPER-" + secrets.token_urlsafe(12).replace("-", "").replace("_", "").upper()[:16]
            digest = _key_hash(code)
            conn.execute("""INSERT INTO activation_keys
                (key_hash,plan_code,credits,duration_days,created_by,created_at)
                VALUES (?,?,?,?,?,?)""", (digest, plan_code, credits, duration_days, created_by, _now()))
            keys.append(code)
    return keys


def redeem_activation_key(user_id, code, path=DEFAULT_PATH):
    digest = _key_hash(code)
    now = datetime.now(timezone.utc)
    with _connection(path) as conn:
        key = conn.execute("SELECT * FROM activation_keys WHERE key_hash=?", (digest,)).fetchone()
        if not key or key["status"] != "active":
            raise ValueError("Invalid or already-used activation key")
        # Conditional update makes redemption single-use under concurrent requests.
        changed = conn.execute("""UPDATE activation_keys SET status='redeemed',redeemed_by=?,redeemed_at=?
            WHERE key_hash=? AND status='active'""", (user_id, now.isoformat(), digest)).rowcount
        if changed != 1:
            raise ValueError("Invalid or already-used activation key")
        credits = int(key["credits"])
        if credits:
            reference = "activation:" + digest
            conn.execute("INSERT OR IGNORE INTO wallets(user_id,balance,updated_at) VALUES (?,0,?)",
                         (user_id, now.isoformat()))
            balance = int(conn.execute("SELECT balance FROM wallets WHERE user_id=?", (user_id,)).fetchone()[0])
            new_balance = balance + credits
            conn.execute("UPDATE wallets SET balance=?,updated_at=? WHERE user_id=?", (new_balance, now.isoformat(), user_id))
            conn.execute("""INSERT INTO credit_ledger(user_id,delta,balance_after,kind,reference,note,created_at)
                VALUES (?,?,?,?,?,?,?)""", (user_id, credits, new_balance, "activation", reference,
                    f"Activation plan {key['plan_code']}", now.isoformat()))
        expires_at = None
        if int(key["duration_days"]) > 0:
            existing = conn.execute("""SELECT expires_at FROM subscriptions
                WHERE user_id=? AND plan_code=? AND status='active' AND expires_at>? ORDER BY expires_at DESC LIMIT 1""",
                (user_id, key["plan_code"], now.isoformat())).fetchone()
            base = datetime.fromisoformat(existing["expires_at"]) if existing else now
            expires_at = (base + timedelta(days=int(key["duration_days"]))).isoformat()
            conn.execute("""INSERT INTO subscriptions(user_id,plan_code,starts_at,expires_at,status,source)
                VALUES (?,?,?,?, 'active', ?)""",
                (user_id, key["plan_code"], now.isoformat(), expires_at, "activation_key"))
        balance_row = conn.execute("SELECT balance FROM wallets WHERE user_id=?", (user_id,)).fetchone()
        return {"credits_added": credits, "balance": int(balance_row[0]) if balance_row else 0,
                "plan_code": key["plan_code"], "expires_at": expires_at}


def revoke_activation_key(code, path=DEFAULT_PATH):
    with _connection(path) as conn:
        return conn.execute("UPDATE activation_keys SET status='revoked' WHERE key_hash=? AND status='active'",
                            (_key_hash(code),)).rowcount == 1


def list_users(limit=20, offset=0, path=DEFAULT_PATH):
    with _connection(path) as conn:
        rows = conn.execute("""SELECT u.user_id,u.username,u.first_name,u.join_date,
            COALESCE(w.balance,0) AS balance FROM users u LEFT JOIN wallets w ON w.user_id=u.user_id
            ORDER BY u.join_date DESC LIMIT ? OFFSET ?""", (limit, offset)).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    return [dict(row) for row in rows], total


def list_activation_keys(limit=20, path=DEFAULT_PATH):
    with _connection(path) as conn:
        rows = conn.execute("""SELECT plan_code,credits,duration_days,status,created_by,created_at,
            redeemed_by,redeemed_at FROM activation_keys ORDER BY created_at DESC LIMIT ?""", (limit,)).fetchall()
        return [dict(row) for row in rows]


def list_subscriptions(user_id, path=DEFAULT_PATH):
    with _connection(path) as conn:
        rows = conn.execute("""SELECT plan_code,starts_at,expires_at,status,source FROM subscriptions
            WHERE user_id=? ORDER BY expires_at DESC""", (user_id,)).fetchall()
        return [dict(row) for row in rows]


def record_usage(user_id, service, credits, success, latency_ms, path=DEFAULT_PATH):
    with _connection(path) as conn:
        conn.execute("""INSERT INTO usage_events(user_id,service,credits,success,latency_ms,created_at)
            VALUES (?,?,?,?,?,?)""", (user_id, service, credits, int(bool(success)),
            max(0, int(latency_ms)), _now()))


def get_usage_summary(hours=24, path=DEFAULT_PATH):
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max(1, int(hours)))).isoformat()
    with _connection(path) as conn:
        row = conn.execute("""SELECT COUNT(*) AS requests,
            COALESCE(SUM(success),0) AS successful,
            COALESCE(SUM(CASE WHEN success=0 THEN 1 ELSE 0 END),0) AS failed,
            COALESCE(SUM(CASE WHEN success=1 THEN credits ELSE 0 END),0) AS credits,
            COALESCE(AVG(latency_ms),0) AS avg_latency_ms
            FROM usage_events WHERE created_at>=?""", (cutoff,)).fetchone()
    return {"requests": int(row["requests"]), "successful": int(row["successful"]),
            "failed": int(row["failed"]), "credits": int(row["credits"]),
            "avg_latency_ms": int(row["avg_latency_ms"])}


def get_usage_by_service(hours=24, path=DEFAULT_PATH):
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max(1, int(hours)))).isoformat()
    with _connection(path) as conn:
        rows = conn.execute("""SELECT service,COUNT(*) AS requests,
            SUM(success) AS successful, SUM(CASE WHEN success=0 THEN 1 ELSE 0 END) AS failed,
            SUM(CASE WHEN success=1 THEN credits ELSE 0 END) AS credits
            FROM usage_events WHERE created_at>=? GROUP BY service ORDER BY requests DESC""",
            (cutoff,)).fetchall()
    return [dict(row) for row in rows]
