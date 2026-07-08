"""SQLite接続の共通ユーティリティ（Repository層専用）。

各Botに重複していたWALモード設定・busy_timeout設定・sqlite3/aiosqlite接続処理を集約したもの
（hyoka_botの`_open_sqlite`/`_open_aiosqlite`パターンを土台に一般化）。

**このモジュールは Repository クラスからのみ利用すること。Service/Cogから直接importしない。**

使用方法:
    import os
    import sys
    sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))
    from db_utility import open_sqlite, open_aiosqlite, sqlite_transaction, aiosqlite_transaction
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from typing import AsyncIterator, Iterator, Optional

import aiosqlite

DEFAULT_SQLITE_TIMEOUT_SECONDS = int(os.getenv("SQLITE_TIMEOUT_SECONDS", "30") or 30)


def _apply_pragmas_sync(
    conn: sqlite3.Connection, busy_timeout_seconds: float, busy_timeout_ms: Optional[int] = None
) -> None:
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    ms = busy_timeout_ms if busy_timeout_ms is not None else int(busy_timeout_seconds * 1000)
    conn.execute(f"PRAGMA busy_timeout={ms};")


async def _apply_pragmas_async(conn: aiosqlite.Connection, busy_timeout_seconds: float) -> None:
    await conn.execute("PRAGMA journal_mode=WAL;")
    await conn.execute("PRAGMA synchronous=NORMAL;")
    await conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_seconds * 1000)};")


def open_sqlite(
    path: str,
    timeout_seconds: float = DEFAULT_SQLITE_TIMEOUT_SECONDS,
    check_same_thread: bool = True,
    busy_timeout_ms: Optional[int] = None,
) -> sqlite3.Connection:
    """WALモード・busy_timeout設定済みの同期sqlite3接続を返す。呼び出し側でclose()すること。

    check_same_thread=False は、asyncio.to_thread等で別スレッドから同一接続を
    使い回す既存コードとの互換のために用意している（デフォルトはsqlite3標準のTrue）。

    busy_timeout_ms を指定すると、PRAGMA busy_timeout に timeout_seconds*1000 ではなく
    この値を使う。イベントループを塞がないよう busy_timeout をあえて接続timeoutより
    短く設定している既存コード（例: seaSlot）との互換のために用意している。
    """
    conn = sqlite3.connect(path, timeout=timeout_seconds, check_same_thread=check_same_thread)
    _apply_pragmas_sync(conn, timeout_seconds, busy_timeout_ms=busy_timeout_ms)
    return conn


async def open_aiosqlite(path: str, timeout_seconds: float = DEFAULT_SQLITE_TIMEOUT_SECONDS) -> aiosqlite.Connection:
    """WALモード・busy_timeout設定済みの非同期aiosqlite接続を返す。呼び出し側でclose()すること。"""
    conn = await aiosqlite.connect(path, timeout=timeout_seconds)
    await _apply_pragmas_async(conn, timeout_seconds)
    return conn


@contextmanager
def sqlite_connection(
    path: str,
    timeout_seconds: float = DEFAULT_SQLITE_TIMEOUT_SECONDS,
    check_same_thread: bool = True,
) -> Iterator[sqlite3.Connection]:
    """`with`文で使う同期接続。ブロックを抜けると自動で close する（commit/rollbackは呼び出し側の責務）。"""
    conn = open_sqlite(path, timeout_seconds, check_same_thread=check_same_thread)
    try:
        yield conn
    finally:
        conn.close()


@asynccontextmanager
async def aiosqlite_connection(
    path: str, timeout_seconds: float = DEFAULT_SQLITE_TIMEOUT_SECONDS
) -> AsyncIterator[aiosqlite.Connection]:
    """`async with`文で使う非同期接続。ブロックを抜けると自動で close する。"""
    conn = await open_aiosqlite(path, timeout_seconds)
    try:
        yield conn
    finally:
        await conn.close()


@contextmanager
def sqlite_transaction(
    path: str,
    timeout_seconds: float = DEFAULT_SQLITE_TIMEOUT_SECONDS,
    check_same_thread: bool = True,
) -> Iterator[sqlite3.Connection]:
    """`with`文で使う同期トランザクション。正常終了で commit、例外発生時は rollback して close する。"""
    conn = open_sqlite(path, timeout_seconds, check_same_thread=check_same_thread)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@asynccontextmanager
async def aiosqlite_transaction(
    path: str, timeout_seconds: float = DEFAULT_SQLITE_TIMEOUT_SECONDS
) -> AsyncIterator[aiosqlite.Connection]:
    """`async with`文で使う非同期トランザクション。正常終了で commit、例外発生時は rollback して close する。"""
    conn = await open_aiosqlite(path, timeout_seconds)
    try:
        yield conn
        await conn.commit()
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()
