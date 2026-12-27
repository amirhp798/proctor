"""Settlement: who is paid what, in every way a contest can end, and the books after each."""

import json

import pytest

from conftest import *

TIE_A = "Label POSITIVE for praise and NEGATIVE for dislike, one review at a time."
TIE_B = "Label POSITIVE for praise and NEGATIVE for disgust, one review at a time."
assert len(TIE_A) == len(TIE_B)


def total_credit(c, who_list):
    return sum(credit(c, w) for w in who_list)


def assert_balanced(c):
    b = books(c)
    assert b["ok"] is True, b
    s = stats(c)
    assert int(s["deposited"]) == int(s["paid"]) + int(s["owed"]) + int(s["locked"])


# ---- a champion --------------------------------------------------------------------------------------------------------


def test_the_best_score_wins_the_pool(c, vm):
    cid, _ = graded(c, vm, [(P.alice, OKAY, SALT), (P.bob, GOOD, SALT), (P.carol, BAD, SALT)])
    assert settle(c, vm, cid) == 1
    row = crow(c, cid)
    assert row["status"] == SETTLED and row["champion"] == 1 and row["held"] == "0"
    assert row["ended_note"] == "Champion: entry 1 with 6 of 6."
    assert credit(c, P.bob) == STAKE + PRIZE
    assert credit(c, P.alice) == STAKE and credit(c, P.carol) == STAKE
    assert credit(c, P.sponsor) == 0
    assert record(c, P.bob)["won"] == 1 and record(c, P.alice)["won"] == 0
    assert stats(c)["settled"] == 1
    assert record(c, P.sponsor)["live"] == 0
    assert_balanced(c)


def test_an_unrevealed_stake_goes_to_the_champion(c, vm):
    cid, _ = scene(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT), (P.carol, BEST, SALT)])
    show(c, vm, cid, P.alice, GOOD, SALT)
    show(c, vm, cid, P.bob, OKAY, SALT)  # carol never reveals
    at(vm, REVEAL_END + 1)
    open_exam(c, vm, cid)
    standard_model(vm)
    grade(c, vm, cid, 0)
    grade(c, vm, cid, 1)
    assert settle(c, vm, cid) == 0
    assert credit(c, P.alice) == STAKE + PRIZE + STAKE  # her stake back, the prize and Carol's forfeited stake
    assert credit(c, P.bob) == STAKE
    assert credit(c, P.carol) == 0
    assert_balanced(c)


def test_a_lone_revealer_can_win_alone(c, vm):
    cid, _ = scene(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)])
    show(c, vm, cid, P.alice, GOOD, SALT)
    at(vm, REVEAL_END + 1)
    open_exam(c, vm, cid)
    standard_model(vm)
    grade(c, vm, cid, 0)
    assert settle(c, vm, cid) == 0
    assert credit(c, P.alice) == PRIZE + 2 * STAKE and credit(c, P.bob) == 0
    assert_balanced(c)


def test_a_tie_goes_to_the_shorter_policy(c, vm):
    assert len(BEST) < len(GOOD)
    cid, _ = graded(c, vm, [(P.alice, GOOD, SALT), (P.bob, BEST, SALT)])
    assert settle(c, vm, cid) == 1
    assert credit(c, P.bob) == STAKE + PRIZE and credit(c, P.alice) == STAKE


def test_a_tie_of_length_goes_to_the_earlier_entry(c, vm):
    cid, _ = grading(c, vm, [(P.alice, TIE_A, SALT), (P.bob, TIE_B, SALT)])
    teach(vm, {TIE_A: right(), TIE_B: right()})
    grade(c, vm, cid, 1)
    grade(c, vm, cid, 0)
    assert settle(c, vm, cid) == 0
    assert credit(c, P.alice) == STAKE + PRIZE


def test_the_score_outranks_the_length(c, vm):
    cid, _ = grading(c, vm, [(P.alice, BEST, SALT), (P.bob, OKAY, SALT)])
    teach(vm, {BEST: wrong_at(0), OKAY: right()})  # the long policy scores higher this time
    grade(c, vm, cid, 0)
    grade(c, vm, cid, 1)
    assert settle(c, vm, cid) == 1


def test_scoring_exactly_the_baseline_is_not_enough(c, vm):
    cid, _ = grading(c, vm, [(P.alice, BAD, SALT), (P.bob, FLIP, SALT)])
    assert [grade(c, vm, cid, 0), grade(c, vm, cid, 1)] == [BASELINE, 0]
    assert settle(c, vm, cid) == -1
    assert crow(c, cid)["champion"] == -1


def test_the_pass_mark_decides_who_may_win(c, vm):
    """Six items, baseline three, pass mark five: four right is above the baseline but not enough."""
    cid, _ = grading(c, vm, [(P.alice, BAD, SALT), (P.bob, OKAY, SALT), (P.carol, BEST, SALT)])
    assert crow(c, cid)["pass_mark"] == 5
    teach(vm, {BAD: all_("POSITIVE"), OKAY: wrong_at(0, 1), BEST: wrong_at(0)})
    assert [grade(c, vm, cid, i) for i in range(3)] == [3, 4, 5]
    assert settle(c, vm, cid) == 2  # only Carol's five reaches the mark
    assert credit(c, P.carol) == STAKE + PRIZE


def test_four_of_six_alone_is_unsolved(c, vm):
    cid, _ = grading(c, vm, [(P.alice, OKAY, SALT), (P.bob, BAD, SALT)])
    teach(vm, {OKAY: wrong_at(0, 1), BAD: all_("POSITIVE")})
    assert [grade(c, vm, cid, 0), grade(c, vm, cid, 1)] == [4, 3]
    assert settle(c, vm, cid) == -1


# ---- unsolved ------------------------------------------------------------------------------------------------------


def test_unsolved_returns_the_stakes_and_shares_the_prize(c, vm):
    three = [(P.alice, BAD, SALT), (P.bob, FLIP, SALT), (P.carol, BAD + " ", SALT)]
    cid, _ = grading(c, vm, three, prize=PRIZE + 1)
    teach(vm, {BAD: all_("POSITIVE"), FLIP: wrong_at(*range(N))})
    for i in range(3):
        grade(c, vm, cid, i)
    assert settle(c, vm, cid) == -1
    row = crow(c, cid)
    assert row["status"] == SETTLED and row["champion"] == -1 and "Unsolved" in row["ended_note"]
    share = (PRIZE + 1) // 3
    dust = (PRIZE + 1) - 3 * share
    assert dust == 2
    assert credit(c, P.alice) == STAKE + share + dust  # the first revealed entry takes the dust
    assert credit(c, P.bob) == STAKE + share and credit(c, P.carol) == STAKE + share
    assert credit(c, P.sponsor) == 0
    assert stats(c)["settled"] == 1 and record(c, P.alice)["won"] == 0
    assert_balanced(c)


def test_unsolved_with_a_forfeited_stake(c, vm):
    cid, _ = scene(c, vm, [(P.alice, BAD, SALT), (P.bob, FLIP, SALT), (P.carol, GOOD, SALT)])
    show(c, vm, cid, P.alice, BAD, SALT)
    show(c, vm, cid, P.bob, FLIP, SALT)  # carol, who would have won, never reveals
    at(vm, REVEAL_END + 1)
    open_exam(c, vm, cid)
    teach(vm, {BAD: all_("POSITIVE"), FLIP: wrong_at(*range(N))})
    grade(c, vm, cid, 0)
    grade(c, vm, cid, 1)
    assert settle(c, vm, cid) == -1
    pool = PRIZE + STAKE
    assert credit(c, P.alice) == STAKE + pool // 2 and credit(c, P.bob) == STAKE + pool // 2
    assert credit(c, P.carol) == 0
    assert_balanced(c)


def test_nothing_graded_means_unsolved(c, vm):
    cid, _ = grading(c, vm)
    at(vm, crow(c, cid)["eval_end"] - T0)
    assert settle(c, vm, cid) == -1
    assert credit(c, P.alice) == STAKE + PRIZE // 2 and credit(c, P.bob) == STAKE + PRIZE // 2
    assert_balanced(c)


# ---- timing of the settlement ------------------------------------------------------------------------------------------


def test_settle_waits_for_grading_while_there_is_time(c, vm):
    cid, _ = grading(c, vm)
    grade(c, vm, cid, 1)
    refuse(c, vm, "Grading is not finished.", c.settle, cid, who=P.stranger)
    at(vm, crow(c, cid)["eval_end"] - T0 - 1)
    refuse(c, vm, "Grading is not finished.", c.settle, cid, who=P.stranger)
    at(vm, crow(c, cid)["eval_end"] - T0)
    assert settle(c, vm, cid) == 1  # only Bob was graded, so Bob wins with his four
    assert credit(c, P.bob) == STAKE + PRIZE and credit(c, P.alice) == STAKE
    assert_balanced(c)


def test_settle_early_once_everyone_is_graded(c, vm):
    cid, _ = graded(c, vm)
    assert crow(c, cid)["phase"] == "GRADING"
    assert settle(c, vm, cid) == 0


def test_an_ungraded_entry_cannot_win_but_loses_nothing(c, vm):
    cid, _ = grading(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)])
    grade(c, vm, cid, 1)  # Alice's winning policy is never graded
    at(vm, crow(c, cid)["eval_end"] - T0)
    assert settle(c, vm, cid) == 1
    assert credit(c, P.alice) == STAKE and credit(c, P.bob) == STAKE + PRIZE
    assert_balanced(c)


def test_settle_twice_is_refused(c, vm):
    cid, _ = graded(c, vm)
    settle(c, vm, cid)
    refuse(c, vm, "already ended", c.settle, cid, who=P.stranger)
    refuse(c, vm, "Unknown contest.", c.settle, 9, who=P.stranger)


def test_nothing_else_works_after_settlement(c, vm):
    cid, _ = graded(c, vm)
    settle(c, vm, cid)
    refuse(c, vm, "Grading is not open", c.evaluate, cid, 0, who=P.stranger)
    refuse(c, vm, "can only be opened", c.reveal_exam, cid, json.dumps(EXAM), SALT, who=P.sponsor)
    refuse(c, vm, "reveal window is not open", c.reveal, cid, GOOD, SALT, who=P.alice)
    refuse(c, vm, "commit window is closed", c.commit, cid, "a" * 64, who=P.carol, value=STAKE)
    refuse(c, vm, "Only a contest without entries", c.cancel, cid, who=P.sponsor)


# ---- contests that never reach grading ---------------------------------------------------------------------------------


def test_nobody_entered(c, vm):
    cid = open_contest(c, vm)
    at(vm, REVEAL_END - 1)
    refuse(c, vm, "Too early to settle.", c.settle, cid, who=P.stranger)
    at(vm, REVEAL_END)
    assert settle(c, vm, cid) == -1
    row = crow(c, cid)
    assert row["status"] == VOIDED and row["ended_note"] == "Nobody revealed a policy."
    assert credit(c, P.sponsor) == PRIZE
    assert stats(c)["voided"] == 1 and record(c, P.sponsor)["lapsed"] == 0
    assert_balanced(c)


def test_nobody_revealed_sponsor_collects_the_forfeits(c, vm):
    cid, _ = scene(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)])
    at(vm, REVEAL_END)
    assert settle(c, vm, cid) == -1
    assert credit(c, P.sponsor) == PRIZE + 2 * STAKE
    assert credit(c, P.alice) == 0 and credit(c, P.bob) == 0
    assert_balanced(c)


def test_sponsor_no_show_shares_the_pool_among_revealers(c, vm):
    three = [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT), (P.carol, BEST, SALT)]
    cid, _ = scene(c, vm, three, prize=PRIZE + 1)
    show(c, vm, cid, P.alice, GOOD, SALT)
    show(c, vm, cid, P.carol, BEST, SALT)  # Bob never reveals
    at(vm, SET_END - 1)
    refuse(c, vm, "still has time", c.settle, cid, who=P.stranger)
    at(vm, SET_END)
    assert settle(c, vm, cid) == -1
    row = crow(c, cid)
    assert row["status"] == VOIDED and "did not open the exam" in row["ended_note"]
    pool = PRIZE + 1 + STAKE  # the prize and Bob's forfeited stake
    share, dust = pool // 2, pool % 2
    assert credit(c, P.alice) == STAKE + share + dust and credit(c, P.carol) == STAKE + share
    assert credit(c, P.bob) == 0 and credit(c, P.sponsor) == 0
    assert record(c, P.sponsor)["lapsed"] == 1
    assert stats(c)["voided"] == 1 and record(c, P.sponsor)["live"] == 0
    assert_balanced(c)


def test_settling_while_the_exam_window_is_open(c, vm):
    cid, _ = revealed(c, vm)
    refuse(c, vm, "still has time", c.settle, cid, who=P.stranger)


def test_a_lapsed_sponsor_cannot_open_the_exam_late(c, vm):
    cid, _ = revealed(c, vm)
    at(vm, SET_END)
    refuse(c, vm, "can only be opened after", c.reveal_exam, cid, json.dumps(EXAM), SALT, who=P.sponsor)
    settle(c, vm, cid)
    assert crow(c, cid)["status"] == VOIDED


def test_settle_in_the_commit_window_is_refused(c, vm):
    cid = open_contest(c, vm)
    join(c, vm, cid, P.alice)
    refuse(c, vm, "Too early to settle.", c.settle, cid, who=P.stranger)


# ---- collecting ------------------------------------------------------------------------------------------------------


def test_collect_pays_out_and_clears_the_credit(c, vm, ledger):
    cid, _ = graded(c, vm)
    settle(c, vm, cid)
    assert collect(c, vm, P.alice) == STAKE + PRIZE
    assert ledger.sent == [(hx(P.alice), STAKE + PRIZE)]
    assert credit(c, P.alice) == 0
    refuse(c, vm, "Nothing to collect.", c.collect, who=P.alice)
    assert ledger.count() == 1
    assert credit(c, P.bob) == STAKE
    assert_balanced(c)
    assert collect(c, vm, P.bob) == STAKE
    assert ledger.total() == PRIZE + 2 * STAKE
    s = stats(c)
    assert s["owed"] == "0" and s["locked"] == "0" and s["paid"] == s["deposited"] == str(PRIZE + 2 * STAKE)
    assert_balanced(c)


def test_collect_with_nothing_owed(c, vm, ledger):
    refuse(c, vm, "Nothing to collect.", c.collect, who=P.stranger)
    cid = open_contest(c, vm)
    refuse(c, vm, "Nothing to collect.", c.collect, who=P.sponsor)  # a prize still locked is not a credit
    assert ledger.count() == 0


def test_collect_before_settlement_is_empty(c, vm, ledger):
    cid, _ = grading(c, vm)
    for who in (P.alice, P.bob, P.sponsor):
        refuse(c, vm, "Nothing to collect.", c.collect, who=who)
    assert ledger.count() == 0


def test_credits_accumulate_across_contests(c, vm, ledger):
    wins = 0
    for k in range(3):
        cid, _ = graded(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)], sponsor=P.extra[k])
        settle(c, vm, cid)
        wins += 1
    assert credit(c, P.alice) == 3 * (STAKE + PRIZE) and record(c, P.alice) == {"hosted": 0, "lapsed": 0, "entered": 3, "won": 3, "live": 0}
    assert collect(c, vm, P.alice) == 3 * (STAKE + PRIZE)
    assert ledger.to(P.alice) == 3 * (STAKE + PRIZE)
    assert_balanced(c)


def test_a_sponsor_who_also_plays_elsewhere_collects_both(c, vm, ledger):
    a, _ = graded(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)], sponsor=P.carol)  # Carol sponsors
    settle(c, vm, a)
    # Carol never reveals her exam commitment... no: she did. Now Carol enters another contest of Dave's and wins
    b, _ = graded(c, vm, [(P.carol, GOOD, SALT), (P.bob, OKAY, SALT)], sponsor=P.dave)
    settle(c, vm, b)
    assert credit(c, P.carol) == STAKE + PRIZE
    assert collect(c, vm, P.carol) == STAKE + PRIZE
    assert_balanced(c)


# ---- the books ---------------------------------------------------------------------------------------------------------


def test_solvency_holds_through_every_phase(c, vm):
    cid, players = scene(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT), (P.carol, BAD, SALT)])
    assert_balanced(c)
    assert books(c)["held"] == str(PRIZE + 3 * STAKE) == books(c)["locked"]
    for who, policy, salt in players:
        show(c, vm, cid, who, policy, salt)
        assert_balanced(c)
    at(vm, REVEAL_END + 1)
    open_exam(c, vm, cid)
    standard_model(vm)
    for i in range(3):
        grade(c, vm, cid, i)
        assert_balanced(c)
    settle(c, vm, cid)
    assert books(c)["held"] == "0" and books(c)["locked"] == "0"
    assert int(books(c)["owed"]) == PRIZE + 3 * STAKE
    for who, _, _ in players:
        collect(c, vm, who)
    assert books(c)["owed"] == "0" and books(c)["paid"] == books(c)["deposited"]


def test_two_contests_do_not_mix_their_money(c, vm):
    a, _ = graded(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)], prize=PRIZE, sponsor=P.sponsor)
    b, _ = graded(c, vm, [(P.carol, GOOD, SALT), (P.dave, OKAY, SALT)], prize=3 * PRIZE, sponsor=P.sponsor2, stake=2 * STAKE)
    settle(c, vm, b)
    assert credit(c, P.carol) == 2 * STAKE + 3 * PRIZE and credit(c, P.dave) == 2 * STAKE
    assert crow(c, a)["held"] == str(PRIZE + 2 * STAKE) and crow(c, b)["held"] == "0"
    assert_balanced(c)
    settle(c, vm, a)
    assert credit(c, P.alice) == STAKE + PRIZE
    assert_balanced(c)


def test_a_sponsor_with_a_rival_prize_is_unaffected(c, vm):
    a = open_contest(c, vm, prize=5 * PRIZE)
    b = open_contest(c, vm, prize=PRIZE)
    act(vm, P.sponsor)
    c.cancel(b)
    assert credit(c, P.sponsor) == PRIZE and crow(c, a)["held"] == str(5 * PRIZE)
    assert_balanced(c)


# ---- the pass mark ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "count,baseline,mark",
    [(4, 2, 3), (5, 3, 4), (6, 3, 5), (7, 4, 6), (8, 4, 6), (9, 5, 7), (10, 5, 8)],
)
def test_pass_mark_formula(c, count, baseline, mark):
    assert mod()._pass_mark(count, baseline) == mark


TEN = [{"text": f"A positive review number {i} for the exam.", "label": "POSITIVE"} for i in range(5)] + [
    {"text": f"A negative review number {i} for the exam.", "label": "NEGATIVE"} for i in range(5)
]
TEN_LABELS = [r["label"] for r in TEN]


def test_a_lucky_policy_below_the_pass_mark_does_not_win(c, vm):
    cid, _ = scene(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)], exam=TEN, n_cases=10)
    show(c, vm, cid, P.alice, GOOD, SALT)
    show(c, vm, cid, P.bob, OKAY, SALT)
    at(vm, REVEAL_END + 1)
    open_exam(c, vm, cid, exam=TEN)
    row = crow(c, cid)
    assert row["baseline"] == 5 and row["pass_mark"] == 8
    flip = {"POSITIVE": "NEGATIVE", "NEGATIVE": "POSITIVE"}
    seven = [flip[x] if i in (0, 1, 2) else x for i, x in enumerate(TEN_LABELS)]  # 7 of 10: above the best constant, below the mark
    teach(vm, {GOOD: seven, OKAY: seven}, items=TEN)
    assert grade(c, vm, cid, 0) == 7 and grade(c, vm, cid, 1) == 7
    assert settle(c, vm, cid) == -1
    assert crow(c, cid)["champion"] == -1 and "pass mark" in crow(c, cid)["ended_note"]
    assert credit(c, P.alice) == STAKE + PRIZE // 2 and credit(c, P.bob) == STAKE + PRIZE // 2
    assert_balanced(c)


def test_exactly_the_pass_mark_wins(c, vm):
    cid, _ = scene(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)], exam=TEN, n_cases=10)
    show(c, vm, cid, P.alice, GOOD, SALT)
    show(c, vm, cid, P.bob, OKAY, SALT)
    at(vm, REVEAL_END + 1)
    open_exam(c, vm, cid, exam=TEN)
    flip = {"POSITIVE": "NEGATIVE", "NEGATIVE": "POSITIVE"}
    eight = [flip[x] if i in (0, 1) else x for i, x in enumerate(TEN_LABELS)]
    seven = [flip[x] if i in (0, 1, 2) else x for i, x in enumerate(TEN_LABELS)]
    teach(vm, {GOOD: seven, OKAY: eight}, items=TEN)
    grade(c, vm, cid, 0)
    grade(c, vm, cid, 1)
    assert settle(c, vm, cid) == 1
    assert credit(c, P.bob) == STAKE + PRIZE
    assert_balanced(c)
