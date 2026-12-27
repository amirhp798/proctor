"""The bookkeeping guards: the solvency view must notice broken books, and a settlement must refuse to pay out of them."""

from conftest import *


def _u256():
    return mod().u256


def _settled(c, vm):
    cid, _ = graded(c, vm)
    at(vm, REVEAL_END + 500)
    settle(c, vm, cid)
    return cid


def test_solvency_notices_a_debt_that_nobody_booked(c, vm):
    _settled(c, vm)
    assert books(c)["ok"] is True
    c.owed = _u256()(int(c.owed) + 1)
    assert books(c)["ok"] is False


def test_solvency_notices_money_missing_from_the_contests(c, vm):
    cid = open_contest(c, vm)
    assert books(c)["ok"] is True
    # the totals still add up (deposits = paid + owed + locked), but the contests hold less than the contract says is locked
    c.locked = _u256()(int(c.locked) + 7)
    c.deposited = _u256()(int(c.deposited) + 7)
    assert books(c)["ok"] is False
    assert crow(c, cid)["held"] == str(PRIZE)


def test_solvency_notices_money_that_is_locked_but_not_deposited(c, vm):
    open_contest(c, vm)
    c.locked = _u256()(int(c.locked) + 7)
    assert books(c)["ok"] is False


def test_settlement_refuses_to_pay_out_of_broken_books(c, vm):
    cid, _ = graded(c, vm)
    at(vm, REVEAL_END + 500)
    c.contests[cid].held = _u256()(int(c.contests[cid].held) + 1)
    act(vm, P.stranger)
    with vm.expect_revert("Internal accounting error"):
        c.settle(cid)


def test_end_time_is_recorded_for_a_cancelled_contest(c, vm):
    cid = open_contest(c, vm, start=0)
    at(vm, 50)
    act(vm, P.sponsor)
    c.cancel(cid)
    assert crow(c, cid)["ended_at"] == T0 + 50


def test_end_time_is_recorded_for_a_settled_contest(c, vm):
    cid = _settled(c, vm)
    assert crow(c, cid)["ended_at"] == T0 + REVEAL_END + 500
