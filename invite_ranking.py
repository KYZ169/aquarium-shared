"""フォーラムチャンネルの「招待報告スレッド」からの招待数ランキング集計（全Bot共有）。

invite-keeper-bot で使っていた実装（メンションを招待実績としてカウントし、
メンション直後のテキストから招待した相手の性別を推測する）を、期間・対象フォーラムを
引数化して切り出したもの。invite-keeper-bot の `/招待ランキングを表示する` に加え、
今後の招待戦系イベント（例: event_support側の招待戦）からも同じ集計ロジックを呼べる。

このモジュールは discord.py のオブジェクト（ForumChannel/Thread/Message/Guild）に
依存する（Discord Bot以外への汎用化はしない）。メッセージの送信・整形は呼び出し側の責務。

使用方法:
    import os
    import sys
    sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))
    from invite_ranking import normalize_range, aggregate_forum_ranking, build_rank_lines
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Callable, Optional

import discord
from discord.utils import snowflake_time

MENTION_RE = re.compile(r"<@!?\d+>|(?<!\S)[@＠](?!everyone\b|here\b)\S+")
REAL_MENTION_RE = re.compile(r"<@!?\d+>")
FEMALE_PAT = re.compile(r"(?:♀|女性|女子|女の子|女)(?:\uFE0F|\uFE0E)?")
MALE_PAT = re.compile(r"(?:♂|男性|男子|男の子|男)(?:\uFE0F|\uFE0E)?")
TEMPLATE_HINT_RE = re.compile(r"(?:[【\[]\s*書き方\s*[】\]]|ご記入|テンプレ|見本|サンプル)")


def infer_gender(text: str, start: int) -> Optional[str]:
    """メンション直後(近傍40文字)のテキストから、招待した相手の性別を推測する。
    female/maleの両方が近傍に現れた場合はメンションに近い方を採用する。"""
    end_line = text.find("\n", start)
    if end_line == -1:
        end_line = len(text)
    window = text[start:min(end_line, start + 40)]

    mf = FEMALE_PAT.search(window)
    mm = MALE_PAT.search(window)
    if not mf and not mm:
        return None
    if mf and not mm:
        return "female"
    if mm and not mf:
        return "male"
    return "female" if mf.start() <= mm.start() else "male"


def should_ignore_message(msg: discord.Message, *, is_first_in_thread: bool) -> bool:
    """テンプレ投稿（スレ先頭で実メンション無し、または書き方見本キーワードを含む）を除外する。"""
    text = msg.content or ""
    if is_first_in_thread and not REAL_MENTION_RE.search(text):
        return True
    if TEMPLATE_HINT_RE.search(text):
        return True
    return False


def accumulate_counts(agg: dict[int, dict], key: int) -> dict:
    return agg.setdefault(key, {"total": 0, "male": 0, "female": 0})


def tally_message(msg: discord.Message, agg: dict[int, dict]) -> None:
    """1メッセージ中の招待メンションを集計する（投稿者=招待した人 として加算）。"""
    content = msg.content or ""
    total_add = male_add = female_add = 0
    for m in MENTION_RE.finditer(content):
        total_add += 1
        g = infer_gender(content, m.end())
        if g == "male":
            male_add += 1
        elif g == "female":
            female_add += 1
    if total_add:
        ent = accumulate_counts(agg, msg.author.id)
        ent["total"] += total_add
        ent["male"] += male_add
        ent["female"] += female_add


def normalize_range(
    since_jst: Optional[datetime], until_jst: Optional[datetime]
) -> tuple[Optional[datetime], Optional[datetime]]:
    """JSTの日付範囲を UTC に正規化する。until は当日23:59:59.999999まで含む。
    逆順で渡された場合は入れ替える。

    先に日付の入れ替えを行ってから until の終端拡張を行う（逆に行うと、逆順指定時に
    入れ替え後のuntilが終端拡張されないまま残るバグになるため順序に注意）。
    """
    if since_jst and until_jst and since_jst > until_jst:
        since_jst, until_jst = until_jst, since_jst
    if until_jst:
        until_jst = until_jst.replace(hour=23, minute=59, second=59, microsecond=999999)
    since_utc = since_jst.astimezone(timezone.utc) if since_jst else None
    until_utc = until_jst.astimezone(timezone.utc) if until_jst else None
    return since_utc, until_utc


def message_time_utc(msg: discord.Message) -> datetime:
    """created_at が naive/未設定でも必ず UTC aware で返す（Snowflakeから復元するフォールバック付き）。"""
    t = getattr(msg, "created_at", None)
    if isinstance(t, datetime):
        return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)
    return snowflake_time(msg.id).astimezone(timezone.utc)


def in_range_inclusive(
    ts: datetime, since_utc: Optional[datetime], until_utc: Optional[datetime]
) -> bool:
    if since_utc and ts < since_utc:
        return False
    if until_utc and ts > until_utc:
        return False
    return True


async def aggregate_forum_ranking(
    forum: discord.ForumChannel,
    since_utc: Optional[datetime],
    until_utc: Optional[datetime],
) -> dict[int, dict]:
    """フォーラム内の全スレッド（公開＋アーカイブ、公開/非公開とも）を走査し、
    スレッド作成者本人の投稿からのみ招待メンションを集計する（コメント欄の横槍は無視）。
    戻り値: {user_id: {"total": int, "male": int, "female": int}}
    """
    target_map: dict[int, discord.Thread] = {th.id: th for th in forum.threads}
    try:
        async for th in forum.archived_threads(limit=None):
            target_map.setdefault(th.id, th)
        async for th in forum.archived_threads(private=True, limit=None):
            target_map.setdefault(th.id, th)
    except Exception:
        pass

    agg: dict[int, dict] = {}
    for th in target_map.values():
        owner_id = th.owner_id

        first_id = None
        try:
            async for fm in th.history(limit=1, oldest_first=True):
                first_id = fm.id
        except Exception:
            pass

        seen_msg_ids: set[int] = set()
        async for msg in th.history(limit=None, oldest_first=False):
            if msg.id in seen_msg_ids:
                continue
            seen_msg_ids.add(msg.id)

            if owner_id is not None and msg.author.id != owner_id:
                continue

            created = message_time_utc(msg)
            if not in_range_inclusive(created, since_utc, until_utc):
                continue

            is_first = (msg.id == first_id) if first_id else False
            if should_ignore_message(msg, is_first_in_thread=is_first):
                continue

            tally_message(msg, agg)

    return agg


def build_rank_lines(
    agg: dict[int, dict],
    guild: discord.Guild,
    key_name: str,
    title_suffix: str,
    *,
    resolve_user_fallback: Optional[Callable[[int], Optional[discord.abc.User]]] = None,
) -> list[str]:
    """集計結果を「🥇 mention — 見出し N（内訳: ♂x ♀y / 計z）」形式の行リストに変換する。

    resolve_user_fallback: guild.get_member() で解決できない場合に呼ぶフォールバック
    （例: bot.get_user）。省略時はメンバーキャッシュのみで解決を試みる。
    """
    rows = sorted(agg.items(), key=lambda kv: kv[1][key_name], reverse=True)
    lines: list[str] = []
    rank = 0
    for uid, ent in rows:
        val = ent[key_name]
        if val <= 0:
            continue
        rank += 1
        medal = "🥇" if rank == 1 else "🥈" if rank == 2 else "🥉" if rank == 3 else f"{rank}."
        member = guild.get_member(uid) or (resolve_user_fallback(uid) if resolve_user_fallback else None)
        mention = (getattr(member, "mention", None) if member else None) or f"<@{uid}>"
        lines.append(
            f"{medal} **{mention}** — {title_suffix} {val}"
            f"（内訳: ♂{ent['male']} ♀{ent['female']} / 計{ent['total']}）"
        )
    return lines or ["（該当なし）"]
