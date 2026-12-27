"""The shortest path through the whole contract: deploy, sponsor, enter, reveal, open the exam, grade, settle, collect."""

import json

from conftest import *


def test_deploys_and_is_empty(c):
    s = stats(c)
    assert s["contests"] == 0 and s["deposited"] == "0"
    assert books(c)["ok"] is True


def test_open_contest_reads_back(c, vm):
    cid = open_contest(c, vm)
    row = crow(c, cid)
    assert cid == 0
    assert row["status"] == OPEN and row["phase"] == "COMMIT"
    assert row["sponsor"] == hx(P.sponsor)
    assert row["labels"] == ["POSITIVE", "NEGATIVE"]
    assert row["prize"] == str(PRIZE) and row["stake"] == str(STAKE) and row["held"] == str(PRIZE)
    assert row["n_cases"] == N and row["cases"] == []
    assert row["practice"] == PRACTICE
    assert row["set_commit"] == exam_commitment(P.sponsor, SALT)
    assert books(c)["ok"] is True


def test_full_round(c, vm, ledger):
    cid, players = grading(c, vm)
    assert crow(c, cid)["status"] == GRADING and crow(c, cid)["baseline"] == BASELINE
    assert grade(c, vm, cid, 0) == N
    assert grade(c, vm, cid, 1) == N - 1
    assert settle(c, vm, cid) == 0
    row = crow(c, cid)
    assert row["status"] == SETTLED and row["champion"] == 0 and row["held"] == "0"
    assert credit(c, P.alice) == STAKE + PRIZE  # her own stake back plus the whole prize
    assert credit(c, P.bob) == STAKE  # a revealed loser gets the stake back
    assert books(c)["ok"] is True
    assert collect(c, vm, P.alice) == STAKE + PRIZE
    assert collect(c, vm, P.bob) == STAKE
    assert ledger.to(P.alice) == STAKE + PRIZE and ledger.to(P.bob) == STAKE
    assert credit(c, P.alice) == 0
    s = stats(c)
    assert s["deposited"] == s["paid"] and s["owed"] == "0" and s["locked"] == "0"
    assert books(c)["ok"] is True
