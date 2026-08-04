"""role_gated_poll.py のユニットテスト（層/性別解決・投票可否・集計・順位付け）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from role_gated_poll import (
    Candidate,
    PollTierConfig,
    VoteRecord,
    can_vote,
    candidate_tiers,
    list_candidates,
    resolve_gender,
    resolve_tier,
    tally,
    winners,
)

CONFIG = PollTierConfig(
    tier_role_ids={"shake": 1, "tai": 2, "maguro": 3},
    gender_role_ids={"male": 10, "female": 20},
    voter_can_vote_for={
        "shake": frozenset({"tai", "maguro"}),
        "tai": frozenset({"maguro"}),
        "maguro": frozenset(),
    },
)


def test_resolve_tier_and_gender():
    assert resolve_tier([1, 10], CONFIG) == "shake"
    assert resolve_tier([3, 20], CONFIG) == "maguro"
    assert resolve_tier([999], CONFIG) is None
    assert resolve_gender([2, 10], CONFIG) == "male"
    assert resolve_gender([2, 20], CONFIG) == "female"
    assert resolve_gender([2], CONFIG) is None


def test_can_vote_matrix():
    assert can_vote("shake", "tai", CONFIG) is True
    assert can_vote("shake", "maguro", CONFIG) is True
    assert can_vote("tai", "tai", CONFIG) is False
    assert can_vote("tai", "maguro", CONFIG) is True
    assert can_vote("maguro", "tai", CONFIG) is False
    assert can_vote(None, "tai", CONFIG) is False
    assert can_vote("shake", None, CONFIG) is False


def test_candidate_tiers_excludes_voter_only_tiers():
    # shake はどの voter_can_vote_for の値にも登場しない = 投票専用で候補にはならない
    assert candidate_tiers(CONFIG) == frozenset({"tai", "maguro"})


def test_list_candidates_filters_by_tier_and_gender():
    members = [
        (101, [2, 10], "タイ男A"),  # tai male
        (102, [2, 20], "タイ女A"),  # tai female
        (103, [3, 10], "マグロ男A"),  # maguro male
        (104, [1, 10], "シャケ男A"),  # shake -> 候補外
        (105, [10], "性別のみ"),  # 層不明 -> 候補外
    ]
    all_candidates = list_candidates(members, CONFIG)
    assert {c.member_id for c in all_candidates} == {101, 102, 103}

    tai_male_only = list_candidates(members, CONFIG, tier="tai", gender="male")
    assert [c.member_id for c in tai_male_only] == [101]


def test_tally_ranks_within_each_tier_gender_group_with_ties():
    candidates = [
        Candidate(member_id=101, tier="tai", gender="male"),
        Candidate(member_id=102, tier="tai", gender="male"),
        Candidate(member_id=103, tier="tai", gender="male"),
        Candidate(member_id=201, tier="maguro", gender="female"),
    ]
    votes = [
        VoteRecord(voter_id=1, candidate_id=101),
        VoteRecord(voter_id=2, candidate_id=101),
        VoteRecord(voter_id=3, candidate_id=102),
        VoteRecord(voter_id=4, candidate_id=102),
        VoteRecord(voter_id=5, candidate_id=103),
        VoteRecord(voter_id=6, candidate_id=201),
    ]
    result = tally(votes, candidates)

    tai_male = {r.candidate_id: r for r in result[("tai", "male")]}
    assert tai_male[101].votes == 2 and tai_male[101].rank == 1
    assert tai_male[102].votes == 2 and tai_male[102].rank == 1  # 同数は同順位
    assert tai_male[103].votes == 1 and tai_male[103].rank == 3  # 次点は2位を飛ばして3位

    maguro_female = result[("maguro", "female")]
    assert len(maguro_female) == 1
    assert maguro_female[0].candidate_id == 201 and maguro_female[0].rank == 1


def test_tally_ignores_votes_for_unknown_candidates():
    candidates = [Candidate(member_id=101, tier="tai", gender="male")]
    votes = [VoteRecord(voter_id=1, candidate_id=999)]
    result = tally(votes, candidates)
    assert result[("tai", "male")][0].votes == 0


def test_winners_returns_only_top_n_rank_including_ties():
    candidates = [
        Candidate(member_id=101, tier="tai", gender="male"),
        Candidate(member_id=102, tier="tai", gender="male"),
        Candidate(member_id=103, tier="tai", gender="male"),
    ]
    votes = [
        VoteRecord(voter_id=1, candidate_id=101),
        VoteRecord(voter_id=2, candidate_id=101),
        VoteRecord(voter_id=3, candidate_id=102),
        VoteRecord(voter_id=4, candidate_id=102),
        VoteRecord(voter_id=5, candidate_id=103),
    ]
    result = tally(votes, candidates)
    top1 = winners(result, top_n=1)
    assert {r.candidate_id for r in top1[("tai", "male")]} == {101, 102}
