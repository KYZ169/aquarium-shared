"""ロール×性別でゲート付けした匿名指名投票の汎用ロジック。

「対象ロール(層)×性別ロールで候補者を絞り込み、投票者は自分の層に応じて
投票できる候補層が変わる」という人気投票系イベント（例: シャケはタイ/マグロ両方に
投票可、タイはマグロのみ、マグロは投票不可）を、イベントごとに再実装せず
config一本で表現するためのモジュール。

Discord/SQLiteには依存しない純粋ロジックのみを提供する。実際のメッセージ送信・
投票の永続化（1人1票の担保を含む）は各Botの db.py（例: discord-anon-bot の
upsert_poll_vote 相当）の責務とする。

使用方法:
    import os
    import sys
    sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))
    from role_gated_poll import PollTierConfig, resolve_tier, resolve_gender, can_vote, list_candidates, tally, winners
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Optional


@dataclass(frozen=True)
class PollTierConfig:
    """1つの人気投票イベントの設定。

    tier_role_ids: 候補/投票者の「ランク層」判定用ロールID (層名 -> role_id)。
        例: {"shake": 111, "tai": 222, "maguro": 333}
    gender_role_ids: 性別判定用ロールID (性別名 -> role_id)。例: {"male": 444, "female": 555}
    voter_can_vote_for: 投票者の層 -> 投票してよい候補層の集合。
        例: {"shake": {"tai", "maguro"}, "tai": {"maguro"}, "maguro": set()}
        キーに無い層・空集合の層は投票不可として扱う。
    """
    tier_role_ids: Mapping[str, int]
    gender_role_ids: Mapping[str, int]
    voter_can_vote_for: Mapping[str, frozenset[str]]


def resolve_tier(member_role_ids: Iterable[int], config: PollTierConfig) -> Optional[str]:
    """保持ロールIDから層名を解決する（複数該当時は tier_role_ids の定義順で先勝ち）。"""
    held = set(member_role_ids)
    for tier, role_id in config.tier_role_ids.items():
        if role_id in held:
            return tier
    return None


def resolve_gender(member_role_ids: Iterable[int], config: PollTierConfig) -> Optional[str]:
    """保持ロールIDから性別を解決する（複数該当時は gender_role_ids の定義順で先勝ち）。"""
    held = set(member_role_ids)
    for gender, role_id in config.gender_role_ids.items():
        if role_id in held:
            return gender
    return None


def can_vote(voter_tier: Optional[str], candidate_tier: Optional[str], config: PollTierConfig) -> bool:
    """投票者の層から見て、候補者の層に投票してよいかを判定する。"""
    if voter_tier is None or candidate_tier is None:
        return False
    allowed = config.voter_can_vote_for.get(voter_tier)
    if not allowed:
        return False
    return candidate_tier in allowed


def candidate_tiers(config: PollTierConfig) -> frozenset[str]:
    """候補者になり得る層の集合を返す。

    「候補層」を config に別途持たせず、voter_can_vote_for の値（投票先として
    許可されている層）の和集合から導出する。誰からも投票先として許可されていない層
    （例: 投票専用で候補にはならない「シャケ」）は自動的に候補外になる。
    """
    result: set[str] = set()
    for allowed in config.voter_can_vote_for.values():
        result |= set(allowed)
    return frozenset(result)


@dataclass(frozen=True)
class Candidate:
    member_id: int
    tier: str
    gender: str
    display_name: str = ""


def list_candidates(
    members: Iterable[tuple[int, Iterable[int], str]],
    config: PollTierConfig,
    *,
    tier: Optional[str] = None,
    gender: Optional[str] = None,
) -> list[Candidate]:
    """(member_id, 保持ロールIDの列, display_name) のイテラブルから、層・性別の両方が
    解決できたメンバーだけを候補者として抽出する。tier/gender を指定すればさらに絞り込む。
    """
    eligible_tiers = candidate_tiers(config)
    result: list[Candidate] = []
    for member_id, role_ids, display_name in members:
        t = resolve_tier(role_ids, config)
        g = resolve_gender(role_ids, config)
        if t is None or g is None or t not in eligible_tiers:
            continue
        if tier is not None and t != tier:
            continue
        if gender is not None and g != gender:
            continue
        result.append(Candidate(member_id=member_id, tier=t, gender=g, display_name=display_name))
    return result


@dataclass(frozen=True)
class VoteRecord:
    voter_id: int
    candidate_id: int


@dataclass(frozen=True)
class RankedResult:
    candidate_id: int
    votes: int
    rank: int


def tally(
    votes: Iterable[VoteRecord],
    candidates: Iterable[Candidate],
) -> dict[tuple[str, str], list[RankedResult]]:
    """(層, 性別) ごとに候補者の得票数を集計し、得票数降順で順位付けする。
    同数は同順位（例: 1,1,3位）。1人1票の担保は呼び出し側のストレージ層の責務とし、
    ここでは渡された votes をそのまま数える。
    """
    candidate_by_id = {c.member_id: c for c in candidates}
    counts: dict[int, int] = {c.member_id: 0 for c in candidates}
    for v in votes:
        if v.candidate_id in counts:
            counts[v.candidate_id] += 1

    grouped: dict[tuple[str, str], list[tuple[int, int]]] = {}
    for cid, cnt in counts.items():
        c = candidate_by_id[cid]
        grouped.setdefault((c.tier, c.gender), []).append((cid, cnt))

    out: dict[tuple[str, str], list[RankedResult]] = {}
    for key, rows in grouped.items():
        rows.sort(key=lambda r: r[1], reverse=True)
        ranked: list[RankedResult] = []
        prev_votes: Optional[int] = None
        prev_rank = 0
        for idx, (cid, cnt) in enumerate(rows, start=1):
            if cnt == prev_votes:
                rank = prev_rank
            else:
                rank = idx
                prev_rank = rank
                prev_votes = cnt
            ranked.append(RankedResult(candidate_id=cid, votes=cnt, rank=rank))
        out[key] = ranked
    return out


def winners(
    tally_result: Mapping[tuple[str, str], list[RankedResult]],
    *,
    top_n: int = 1,
) -> dict[tuple[str, str], list[RankedResult]]:
    """各(層, 性別)グループの上位 top_n 件（同着含む）だけを抜き出す。"""
    return {key: [r for r in ranked if r.rank <= top_n] for key, ranked in tally_result.items()}
