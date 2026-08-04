"""「順位 → 報酬アクション一覧」を config 一本で表現する汎用の報酬配布エンジン。

人気投票・招待戦のようなランキング系イベントは毎回「1位はロール＋評価★4、
2位は評価★3」のような表彰テーブルを持つ。これをイベントごとにベタ書きせず、
RewardTable（rank -> RewardAction の列）として定義し、当選者に対して一括実行する。

実際に他Bot（hyoka_bot の評価DB、hotel_creater の voucher DB 等）へ書き込む部分は
Discordランタイムからは疎結合な別プロセスなので、event_support/garden_bridge.py が
採用している「消費側Botが対象DBへの薄いRepositoryを持つ」パターンに従い、
RewardAction.apply() の実装として各Bot側に用意すること（本モジュールはその型を
定義するだけで、具体的なDBアクセスは持たない）。

使用方法:
    import os
    import sys
    sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))
    from reward_table import RewardAction, RewardTable, distribute_rewards
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable, Mapping, Protocol, Sequence


class RewardAction(Protocol):
    """1つの報酬アクション（ロール付与・評価付与・voucher付与・shell付与 等）の最小契約。

    具体的な実装（対象Botとの疎通方法）は呼び出し側が用意する。例えば:
      - discord.Member.add_roles を呼ぶだけの RoleGrantAction（同一プロセス内で完結）
      - hyoka_bot の評価DBに直接書き込む HyokaEvaluationAction（garden_bridge と同じ
        Repository越しの直接DB書き込みパターン）
    """

    label: str

    async def apply(self, member_id: int) -> str:
        """報酬を実際に付与し、結果メッセージ（監査ログ・通知用の短い説明文）を返す。
        失敗時は例外を投げる（呼び出し側の distribute_rewards が捕捉して結果に記録する）。
        """
        ...


@dataclass(frozen=True)
class RewardTier:
    """1つの順位帯に対する報酬定義。"""
    max_rank: int  # この順位以下（1始まり、同着含む）に適用する
    actions: Sequence[RewardAction]
    label: str = ""


@dataclass(frozen=True)
class RewardTable:
    """順位 -> 報酬アクション群 の定義。tiers は max_rank 昇順で先勝ち評価する。"""
    tiers: Sequence[RewardTier]

    def actions_for_rank(self, rank: int) -> tuple[RewardAction, ...]:
        for tier in sorted(self.tiers, key=lambda t: t.max_rank):
            if rank <= tier.max_rank:
                return tuple(tier.actions)
        return ()


@dataclass(frozen=True)
class RewardOutcome:
    member_id: int
    rank: int
    action_label: str
    ok: bool
    detail: str = ""


async def distribute_rewards(
    winners: Mapping[int, int],
    table: RewardTable,
    *,
    on_progress: Callable[[RewardOutcome], Awaitable[None]] | None = None,
) -> list[RewardOutcome]:
    """当選者 {member_id: rank} に対し、順位に応じた報酬アクションを順番に実行する。

    1件のアクション失敗が他の当選者・他のアクションの実行を止めないよう、
    例外はここで捕捉して RewardOutcome(ok=False) として記録する（配布処理全体は継続）。
    on_progress を渡すと、各アクション実行のたびに通知できる（進捗ログ・管理者通知向け）。
    """
    outcomes: list[RewardOutcome] = []
    for member_id, rank in winners.items():
        for action in table.actions_for_rank(rank):
            try:
                detail = await action.apply(member_id)
                outcome = RewardOutcome(member_id=member_id, rank=rank, action_label=action.label, ok=True, detail=detail)
            except Exception as e:
                outcome = RewardOutcome(member_id=member_id, rank=rank, action_label=action.label, ok=False, detail=str(e))
            outcomes.append(outcome)
            if on_progress is not None:
                await on_progress(outcome)
    return outcomes
