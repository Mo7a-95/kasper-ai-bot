"""Transactional internal credit wallet for Kasper AI.

Credits are an internal unit only. This module does not process payments.
"""
from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from typing import Iterator

DB_PATH = os.getenv("BILLING_DB_PATH", "memory.db")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_wallet(db_path: str | None = None) -> None:
    path = db_path or DB_PATH
    conn = sqlite3.connect(path, timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS wallets (
            user_id INTEGER PRIMARY KEY,
            balance INTEGER NOT NULL DEFAULT 0 CHECK(balance >= 0),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS wallet_ledger (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            amount INTEGER NOT NULL,
            entry_type TEXT NOT NULL CHECK(entry_type IN
                ('credit','reserve','capture','refund','adjustment')),
            reference_id TEXT,
            note TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, entry_type, reference_id)
        );
        CREATE TABLE IF NOT EXISTS wallet_reservations (
            reservation_id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            amount INTEGER NOT NULL CHECK(amount > 0),
            status TEXT NOT NULL CHECK(status IN ('reserved','captured','refunded')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        conn.commit()
    finally:
        conn.close()


def get_balance(user_id: int, db_path: str | None = None) -> int:
    conn = sqlite3.connect(db_path or DB_PATH, timeout=30)
    try:
        row = conn.execute("SELECT balance FROM wallets WHERE user_id=?", (user_id,)).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def credit_wallet(user_id: int, amount: int, reference_id: str,
                  note: str = "", db_path: str | None = None) -> int:
    if amount <= 0 or not reference_id:
        raise ValueError("amount must be positive and reference_id is required")
    conn = sqlite3.connect(db_path or DB_PATH, timeout=30, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT OR IGNORE INTO wallets(user_id,balance) VALUES (?,0)", (user_id,))
        cur = conn.execute(
            """INSERT OR IGNORE INTO wallet_ledger
               (id,user_id,amount,entry_type,reference_id,note)
               VALUES (?,?,?,?,?,?)""",
            (str(uuid.uuid4()), user_id, amount, "credit", reference_id, note)
        )
        if cur.rowcount:
            conn.execute("UPDATE wallets SET balance=balance+?,updated_at=CURRENT_TIMESTAMP WHERE user_id=?",
                         (amount, user_id))
        balance = conn.execute("SELECT balance FROM wallets WHERE user_id=?", (user_id,)).fetchone()[0]
        conn.commit()
        return int(balance)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def reserve_credits(user_id: int, amount: int, db_path: str | None = None) -> str:
    if amount <= 0:
        raise ValueError("amount must be positive")
    conn = sqlite3.connect(db_path or DB_PATH, timeout=30, isolation_level=None)
    reservation_id = str(uuid.uuid4())
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT OR IGNORE INTO wallets(user_id,balance) VALUES (?,0)", (user_id,))
        row = conn.execute("SELECT balance FROM wallets WHERE user_id=?", (user_id,)).fetchone()
        if row[0] < amount:
            raise ValueError("insufficient credits")
        conn.execute("UPDATE wallets SET balance=balance-?,updated_at=CURRENT_TIMESTAMP WHERE user_id=?",
                     (amount, user_id))
        conn.execute("INSERT INTO wallet_reservations(reservation_id,user_id,amount,status) VALUES (?,?,?,'reserved')",
                     (reservation_id, user_id, amount))
        conn.execute("INSERT INTO wallet_ledger(id,user_id,amount,entry_type,reference_id,note) VALUES (?,?,?,?,?,?)",
                     (str(uuid.uuid4()), user_id, -amount, "reserve", reservation_id, "Generation reservation"))
        conn.commit()
        return reservation_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def settle_reservation(reservation_id: str, success: bool,
                       db_path: str | None = None) -> str:
    conn = sqlite3.connect(db_path or DB_PATH, timeout=30, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT user_id,amount,status FROM wallet_reservations WHERE reservation_id=?",
            (reservation_id,)
        ).fetchone()
        if not row:
            raise ValueError("reservation not found")
        user_id, amount, status = row
        target = "captured" if success else "refunded"
        if status == target:
            conn.commit()
            return status
        if status != "reserved":
            raise ValueError("reservation already settled differently")
        if not success:
            conn.execute("UPDATE wallets SET balance=balance+?,updated_at=CURRENT_TIMESTAMP WHERE user_id=?",
                         (amount, user_id))
            conn.execute("INSERT INTO wallet_ledger(id,user_id,amount,entry_type,reference_id,note) VALUES (?,?,?,?,?,?)",
                         (str(uuid.uuid4()), user_id, amount, "refund", reservation_id, "Generation failed"))
        else:
            conn.execute("INSERT INTO wallet_ledger(id,user_id,amount,entry_type,reference_id,note) VALUES (?,?,?,?,?,?)",
                         (str(uuid.uuid4()), user_id, 0, "capture", reservation_id, "Generation completed"))
        conn.execute("UPDATE wallet_reservations SET status=?,updated_at=CURRENT_TIMESTAMP WHERE reservation_id=?",
                     (target, reservation_id))
        conn.commit()
        return target
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
