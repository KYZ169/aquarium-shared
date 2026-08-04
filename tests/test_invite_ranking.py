"""invite_ranking.py のユニットテスト（純粋ロジック部分のみ。discord.py実オブジェクトは使わない）。"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from invite_ranking import (
    accumulate_counts,
    build_rank_lines,
    infer_gender,
    in_range_inclusive,
    normalize_range,
    should_ignore_message,
    tally_message,
)

JST = timezone(timedelta(hours=9))


class _FakeAuthor:
    def __init__(self, id_: int):
        self.id = id_


class _FakeMessage:
    def __init__(self, content: str, author_id: int):
        self.content = content
        self.author = _FakeAuthor(author_id)


class _FakeMember:
    def __init__(self, mention: str):
        self.mention = mention


class _FakeGuild:
    def __init__(self, members: dict[int, _FakeMember]):
        self._members = members

    def get_member(self, uid: int):
        return self._members.get(uid)


def test_infer_gender_prefers_nearest_marker_when_both_present():
    text = "招待 <@111>♀男の子でした"
    assert infer_gender(text, text.index(">") + 1) == "female"


def test_infer_gender_returns_none_when_no_marker_nearby():
    assert infer_gender("招待 <@111> よろしく", 6) is None


def test_should_ignore_message_filters_template_first_post_without_real_mention():
    msg = _FakeMessage("【書き方】@名前 を書いてね", 1)
    assert should_ignore_message(msg, is_first_in_thread=True) is True


def test_should_ignore_message_allows_first_post_with_real_mention():
    msg = _FakeMessage("<@222> 招待しました♂", 1)
    assert should_ignore_message(msg, is_first_in_thread=True) is False


def test_tally_message_splits_by_inferred_gender():
    agg: dict = {}
    msg = _FakeMessage("<@1>♂ <@2>♀ <@3>", 999)
    tally_message(msg, agg)
    ent = accumulate_counts(agg, 999)
    assert ent == {"total": 3, "male": 1, "female": 1}


def test_normalize_range_swaps_reversed_dates_and_includes_full_until_day():
    since = datetime(2026, 7, 31, tzinfo=JST)
    until = datetime(2026, 7, 1, tzinfo=JST)
    since_utc, until_utc = normalize_range(since, until)
    # 逆順で渡しても since <= until になる
    assert since_utc < until_utc
    # until 側は当日の23:59:59.999999まで含む
    assert until_utc.astimezone(JST).hour == 23


def test_in_range_inclusive_boundaries():
    since_utc = datetime(2026, 7, 1, tzinfo=timezone.utc)
    until_utc = datetime(2026, 7, 31, 23, 59, 59, tzinfo=timezone.utc)
    assert in_range_inclusive(since_utc, since_utc, until_utc) is True
    assert in_range_inclusive(until_utc, since_utc, until_utc) is True
    assert in_range_inclusive(datetime(2026, 6, 30, tzinfo=timezone.utc), since_utc, until_utc) is False


def test_build_rank_lines_orders_by_key_and_uses_fallback_resolver():
    agg = {
        1: {"total": 5, "male": 3, "female": 2},
        2: {"total": 5, "male": 4, "female": 1},
        3: {"total": 0, "male": 0, "female": 0},  # 0件は除外される
    }
    guild = _FakeGuild({1: _FakeMember("<@1-cached>")})
    lines = build_rank_lines(
        agg, guild, "male", "男性招待数",
        resolve_user_fallback=lambda uid: _FakeMember(f"<@{uid}-fallback>"),
    )
    assert len(lines) == 2  # user 3 (0件) は除外
    assert lines[0].startswith("🥇")
    assert "<@2-fallback>" in lines[0]  # male=4が1位、guildキャッシュに無いのでfallback解決
    assert "<@1-cached>" in lines[1]
