"""
shared/wallet_base.py

seaSlot・trump が共用する shared.db へのウォレット基盤。
接続設定・リトライ・台帳タグ付け・読み取り系 API を提供する。
各 Bot は bot 固有テーブルの init と書き込み関数のみ自前で持つ。
"""
import sqlite3
import time
import os
import logging
from contextlib import contextmanager
from pathlib import Path

LOGGER = logging.getLogger(__name__)
DEFAULT_DATA_ROOT = Path(os.getenv("AQUARIUM_DATA_ROOT", "/home/user1/data")).expanduser()


def _resolve_db_path() -> str:
    raw = (os.getenv("SHARED_DB_PATH") or str(DEFAULT_DATA_ROOT / "shared" / "shared.db")).strip()
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = DEFAULT_DATA_ROOT / "shared" / path
    resolved = path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    (resolved.parent / "backups").mkdir(parents=True, exist_ok=True)
    LOGGER.info("SHARED_DB_PATH=%s", resolved)
    return str(resolved)


DB_PATH = _resolve_db_path()


def _connect() -> sqlite3.Connection:
    # busy_timeout=500: イベントループをブロックしないよう短めに設定
    conn = sqlite3.connect(DB_PATH, timeout=5, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=500;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def get_connection():
    conn = _connect()
    try:
        yield conn
    finally:
        conn.close()


def _with_retry(fn, retries=5, base_sleep=0.1):
    last_exc: sqlite3.OperationalError | None = None
    for i in range(retries):
        try:
            return fn()
        except sqlite3.OperationalError as e:
            if "database is locked" not in str(e).lower():
                raise
            last_exc = e
            LOGGER.warning("database is locked, retry %d/%d (sleep %.2fs)", i + 1, retries, base_sleep * (i + 1))
            time.sleep(base_sleep * (i + 1))
    LOGGER.error("database is locked after %d retries, giving up: %s", retries, last_exc)
    raise last_exc


def _tag_latest_ledger(
    conn: sqlite3.Connection,
    user_id: str,
    currency: str,
    delta: int,
    balance_after: int,
    source: str,
    note: str = "",
) -> None:
    """balance_ledger トリガー行に source / note を後付けで書き込む。"""
    conn.execute(
        """
        UPDATE balance_ledger
           SET source = ?,
               note = ?
         WHERE id = (
             SELECT id
               FROM balance_ledger
              WHERE user_id = ?
                AND UPPER(currency) = UPPER(?)
                AND delta = ?
                AND balance_after = ?
                AND source = 'db_trigger'
              ORDER BY id DESC
              LIMIT 1
         )
        """,
        (str(source), str(note or ""), str(user_id), str(currency), int(delta), int(balance_after)),
    )


def _ensure_account(conn: sqlite3.Connection, user_id: str, currency: str) -> str:
    """balances 行を保証し、DB に保存されている実際の currency 表記を返す。"""
    row = conn.execute(
        "SELECT currency FROM balances WHERE user_id=? AND UPPER(currency)=UPPER(?) LIMIT 1",
        (user_id, currency),
    ).fetchone()
    actual = row[0] if row else currency
    conn.execute(
        "INSERT OR IGNORE INTO balances(user_id, currency, balance) VALUES(?,?,0)",
        (user_id, actual),
    )
    return actual


# ── 読み取り系（Bot 間で完全共通） ────────────────────────────────────────

def get_balance(user_id: str, currency: str) -> int:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT balance FROM balances WHERE user_id=? AND UPPER(currency)=UPPER(?) LIMIT 1",
            (user_id, currency),
        ).fetchone()
        return int(row[0]) if row else 0


def get_top_balances(currency: str, limit: int = 10) -> list[tuple[str, int]]:
    limit = max(1, min(int(limit), 50))
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT user_id, balance FROM balances "
            "WHERE UPPER(currency)=UPPER(?) "
            "ORDER BY balance DESC, user_id ASC "
            "LIMIT ?",
            (currency, limit),
        ).fetchall()
    return [(str(r[0]), int(r[1])) for r in rows]
