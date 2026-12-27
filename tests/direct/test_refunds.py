"""Refused payable calls. Studio moves the attached value into the contract before a method runs and keeps it there when
the method fails, so open_contest and commit do not raise when they refuse a call that carries value: they credit the
value back to the sender, record why, and return -1."""

import json

import pytest

from conftest import *


def _commit(c, vm, cid, who, value, commitment=None):
    act(vm, who, value)
    out = c.commit(cid, policy_commitment(cid, who, SALT, GOOD) if commitment is None else commitment)
    vm.value = 0
    return out


def test_the_refunded_value_can_be_collected(c, vm, ledger):
    cid = open_contest(c, vm)
    assert _commit(c, vm, cid, P.alice, STAKE // 3) == -1
    assert credit(c, P.alice) == STAKE // 3
    assert refusal(c, P.alice) == {"count": 1, "reason": "Attach exactly the entry stake."}
    assert entry(c, cid, P.alice) is None and crow(c, cid)["entries"] == 0
    assert collect(c, vm, P.alice) == STAKE // 3
    assert ledger.to(P.alice) == STAKE // 3 and credit(c, P.alice) == 0
    s = stats(c)
    assert (s["owed"], s["paid"], s["locked"]) == ("0", str(STAKE // 3), str(PRIZE))
    assert books(c)["ok"] is True


def test_every_refusal_adds_to_the_credit_and_keeps_the_latest_reason(c, vm):
    cid = open_contest(c, vm)
    assert refusal(c, P.alice) == {"count": 0, "reason": ""}
    _commit(c, vm, cid, P.alice, STAKE, commitment="nope")
    _commit(c, vm, cid + 7, P.alice, 5)
    assert refusal(c, P.alice) == {"count": 2, "reason": "Unknown contest."}
    assert credit(c, P.alice) == STAKE + 5
    assert refusal(c, P.bob) == {"count": 0, "reason": ""}  # counted per sender
    assert _commit(c, vm, cid, P.alice, STAKE) == 0  # a refusal does not stand in the way of a good call
    assert credit(c, P.alice) == STAKE + 5 and refusal(c, P.alice)["count"] == 2
    assert books(c)["ok"] is True


def test_a_refusal_without_value_raises_and_records_nothing(c, vm):
    cid = open_contest(c, vm)
    act(vm, P.alice, 0)
    with vm.expect_revert("exactly the entry stake"):
        c.commit(cid, "a" * 64)
    with vm.expect_revert("The prize must be between"):
        c.open_contest(TITLE, BRIEF, LABELS, json.dumps(PRACTICE), "a" * 64, N, STAKE, 5, HOUR, HOUR, HOUR, HOUR)
    assert refusal(c, P.alice) == {"count": 0, "reason": ""} and credit(c, P.alice) == 0


def test_a_full_contest_gives_the_stake_back(c, vm):
    cid = open_contest(c, vm, max_entries=2)
    at(vm, 10)
    join(c, vm, cid, P.alice)
    join(c, vm, cid, P.bob)
    refuse(c, vm, "The contest is full.", c.commit, cid, "a" * 64, who=P.carol, value=STAKE)
    assert credit(c, P.carol) == STAKE


@pytest.mark.parametrize("where", ["contest id", "number of items", "stake", "window"])
def test_arguments_of_the_wrong_type_are_refunded_too(c, vm, where):
    """A custom client can send text where a number belongs; the value must not be lost to the resulting TypeError."""
    cid = open_contest(c, vm)
    args = [TITLE, BRIEF, LABELS, json.dumps(PRACTICE), "a" * 64, N, STAKE, 5, HOUR, HOUR, HOUR, HOUR]
    if where == "contest id":
        refuse(c, vm, "TypeError", c.commit, "0", "a" * 64, who=P.alice, value=STAKE)
        assert credit(c, P.alice) == STAKE
        return
    args[{"number of items": 5, "stake": 6, "window": 8}[where]] = "6"
    refuse(c, vm, "TypeError", c.open_contest, *args, who=P.sponsor2, value=PRIZE)
    assert credit(c, P.sponsor2) == PRIZE and stats(c)["contests"] == cid + 1


def test_refused_contests_do_not_count_against_the_live_limit(c, vm):
    for _ in range(6):
        refuse(c, vm, "64 lower-case hex", c.open_contest, TITLE, BRIEF, LABELS, json.dumps(PRACTICE), "zz", N, STAKE, 5, HOUR, HOUR, HOUR, HOUR, who=P.sponsor, value=PRIZE)
    assert record(c, P.sponsor) == {"hosted": 0, "lapsed": 0, "entered": 0, "won": 0, "live": 0}
    assert open_contest(c, vm) == 0
    assert credit(c, P.sponsor) == 6 * PRIZE and books(c)["ok"] is True


def test_refusal_of_wants_a_real_address(c, vm):
    with vm.expect_revert("not a valid address"):
        c.refusal_of("nobody")
