"""JST日時パース・変換の共通ユーティリティ。

各Botに重複実装されていた以下の関数をそのまま集約したもの（挙動・シグネチャは変更していない）:
    - kame_support._parse_ymd_jst      -> parse_ymd_jst
    - invite-keeper-bot._parse_jst_date_any -> parse_jst_date_any
    - schedule_management.parse_date_flexible_jst -> parse_date_flexible_jst（名前はそのまま）

使用方法:
    import os
    import sys
    sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))
    from jst_datetime import JST, parse_ymd_jst, parse_jst_date_any, parse_date_flexible_jst
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def now_jst() -> datetime:
    return datetime.now(JST)


def parse_ymd_jst(s: str) -> datetime:
    """YYYY-MM-DD 形式のみを受け付ける厳密パーサ（kame_support由来）。
    不正な形式の場合は ValueError を送出する（元実装と同じ挙動）。
    """
    dt = datetime.strptime(s.strip(), "%Y-%m-%d")
    return dt.replace(tzinfo=JST)


_JST_DATE_ANY_SEP = r"[-/.]"


def parse_jst_date_any(s: Optional[str]) -> Optional[datetime]:
    """invite-keeper-bot由来の柔軟な日付パーサ。

    受け付ける形式:
      - 2025-10-20 / 2025/10/20 / 2025.10.20
      - 10-20 / 10/20 / 10.20 （年省略→今年）
      - 10月20日
      - today / yesterday / 明日 / 今日 / 昨日
    返り値は JST の 00:00:00（tz-aware）。
    """
    if not s:
        return None
    txt = s.strip().lower()
    if not txt:
        return None

    now_jst_ = datetime.now(JST).replace(hour=0, minute=0, second=0, microsecond=0)

    # 相対表現
    if txt in ("today", "本日", "今日"):
        return now_jst_
    if txt in ("yesterday", "昨日"):
        return now_jst_.replace() - timedelta(days=1)
    if txt in ("tomorrow", "明日"):
        return now_jst_.replace() + timedelta(days=1)

    # YYYY-MM-DD / YYYY/MM/DD / YYYY.MM.DD
    m = re.match(rf"^(\d{{4}}){_JST_DATE_ANY_SEP}(\d{{1,2}}){_JST_DATE_ANY_SEP}(\d{{1,2}})$", txt)
    if m:
        y, mo, d = map(int, m.groups())
        return datetime(y, mo, d, tzinfo=JST)

    # MM-DD / MM/DD / MM.DD （年省略：今年）
    m = re.match(rf"^(\d{{1,2}}){_JST_DATE_ANY_SEP}(\d{{1,2}})$", txt)
    if m:
        mo, d = map(int, m.groups())
        return datetime(now_jst_.year, mo, d, tzinfo=JST)

    # 10月20日
    m = re.match(r"^(\d{1,2})\s*月\s*(\d{1,2})\s*日$", txt)
    if m:
        mo, d = map(int, m.groups())
        return datetime(now_jst_.year, mo, d, tzinfo=JST)

    # フォールバック（従来書式）
    try:
        return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=JST)
    except Exception:
        return None


def _nfkc_norm(s: str) -> str:
    """schedule_managementの_norm()と同一の正規化（NFKC + 空白圧縮）。parse_date_flexible_jst専用。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s).strip())


def parse_date_flexible_jst(text: str, default_year: Optional[int] = None) -> Optional[datetime]:
    """schedule_management由来の柔軟な日付パーサ。

    受け付ける形式:
      - 今日/明日/明後日（きょう/あす/あした/あさって、today/tomorrow英語表記含む）
      - YYYY-MM-DD / YYYY/MM/DD
      - MM-DD / MM/DD（年省略→default_yearまたは今年）
      - MM月DD日
      - MM/DD(曜日表記)
    """
    t = _nfkc_norm(text).lower()
    now = datetime.now(JST)
    y = default_year or now.year

    if t in ("今日", "きょう", "today"):
        d = now
        return datetime(d.year, d.month, d.day, tzinfo=JST)
    if t in ("明日", "あす", "あした", "tomorrow"):
        d = now + timedelta(days=1)
        return datetime(d.year, d.month, d.day, tzinfo=JST)
    if t in ("明後日", "あさって"):
        d = now + timedelta(days=2)
        return datetime(d.year, d.month, d.day, tzinfo=JST)

    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", t)
    if m:
        y2, mo, d = map(int, m.groups())
        return datetime(y2, mo, d, tzinfo=JST)

    m = re.match(r"^(\d{1,2})[-/](\d{1,2})$", t)
    if m:
        mo, d = map(int, m.groups())
        return datetime(y, mo, d, tzinfo=JST)

    m = re.match(r"^(\d{1,2})月(\d{1,2})日", t)
    if m:
        mo, d = map(int, m.groups())
        return datetime(y, mo, d, tzinfo=JST)

    m = re.match(r"^(\d{1,2})/(\d{1,2})\([^)]+\)$", t)
    if m:
        mo, d = map(int, m.groups())
        return datetime(y, mo, d, tzinfo=JST)

    return None
