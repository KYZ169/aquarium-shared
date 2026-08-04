"""reward_table.py のユニットテスト（順位帯の解決・報酬配布・失敗時の継続動作）。"""
import asyncio
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reward_table import RewardOutcome, RewardTable, RewardTier, distribute_rewards


@dataclass
class _FakeAction:
    label: str
    calls: list = field(default_factory=list)
    fail: bool = False

    async def apply(self, member_id: int) -> str:
        self.calls.append(member_id)
        if self.fail:
            raise RuntimeError(f"{self.label} failed for {member_id}")
        return f"{self.label}:{member_id}"


def test_actions_for_rank_picks_narrowest_tier_matching():
    gold = _FakeAction("gold")
    silver = _FakeAction("silver")
    table = RewardTable(tiers=[
        RewardTier(max_rank=1, actions=[gold]),
        RewardTier(max_rank=2, actions=[silver]),
    ])
    assert table.actions_for_rank(1) == (gold,)
    assert table.actions_for_rank(2) == (silver,)
    assert table.actions_for_rank(3) == ()


def test_distribute_rewards_runs_action_per_winner():
    gold = _FakeAction("gold")
    table = RewardTable(tiers=[RewardTier(max_rank=1, actions=[gold])])

    outcomes = asyncio.run(distribute_rewards({101: 1, 102: 1}, table))

    assert gold.calls == [101, 102]
    assert all(o.ok for o in outcomes)
    assert {o.member_id for o in outcomes} == {101, 102}


def test_distribute_rewards_continues_after_one_action_fails():
    ok_action = _FakeAction("role")
    failing_action = _FakeAction("voucher", fail=True)
    table = RewardTable(tiers=[RewardTier(max_rank=1, actions=[ok_action, failing_action])])

    outcomes = asyncio.run(distribute_rewards({101: 1, 102: 1}, table))

    # 101のvoucher失敗が102の処理を止めない
    assert ok_action.calls == [101, 102]
    assert failing_action.calls == [101, 102]

    by_member = {(o.member_id, o.action_label): o for o in outcomes}
    assert by_member[(101, "role")].ok is True
    assert by_member[(101, "voucher")].ok is False
    assert "failed" in by_member[(101, "voucher")].detail
    assert by_member[(102, "role")].ok is True


def test_distribute_rewards_reports_progress_per_action():
    action = _FakeAction("role")
    table = RewardTable(tiers=[RewardTier(max_rank=1, actions=[action])])
    seen: list[RewardOutcome] = []

    async def on_progress(outcome: RewardOutcome) -> None:
        seen.append(outcome)

    asyncio.run(distribute_rewards({101: 1}, table, on_progress=on_progress))

    assert len(seen) == 1
    assert seen[0].member_id == 101 and seen[0].ok is True


def test_winners_with_no_matching_tier_get_no_actions():
    action = _FakeAction("role")
    table = RewardTable(tiers=[RewardTier(max_rank=1, actions=[action])])

    outcomes = asyncio.run(distribute_rewards({999: 5}, table))

    assert outcomes == []
    assert action.calls == []
