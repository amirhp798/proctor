"""The validator side: when does the network accept a leader's answer vector?

The rule is exact equality. A score decides who is paid, so a validator never accepts "close": one differing label
is a disagreement even when the score would be the same.
"""

import json

import pytest

from conftest import *

LABELS_ = ["POSITIVE", "NEGATIVE"]


def evaluated(c, vm, table=None):
    """A graded entry 0 (the validator for that run is the one captured)."""
    cid, _ = grading(c, vm)
    if table is not None:
        teach(vm, table)
    grade(c, vm, cid, 0)
    return cid


# ---- the pure comparison ---------------------------------------------------------------------------------------------

SAME = [
    ("identical", EXPECTED, EXPECTED, True),
    ("identical with unknowns", ["?"] * N, ["?"] * N, True),
    ("one label differs", wrong_at(2), EXPECTED, False),
    ("same score, different items", wrong_at(0), wrong_at(1), False),
    ("leader says unknown, validator a label", ["?"] + EXPECTED[1:], EXPECTED, False),
    ("leader better than validator", EXPECTED, wrong_at(0, 1), False),
    ("leader worse than validator", wrong_at(0, 1), EXPECTED, False),
    ("too short", EXPECTED[:-1], EXPECTED, False),
    ("too long", EXPECTED + ["POSITIVE"], EXPECTED, False),
    ("empty", [], EXPECTED, False),
    ("a label that is not allowed", ["NEUTRAL"] + EXPECTED[1:], ["NEUTRAL"] + EXPECTED[1:], False),
    ("lower case label", ["positive"] + EXPECTED[1:], ["positive"] + EXPECTED[1:], False),
    ("a number among labels", [1] + EXPECTED[1:], [1] + EXPECTED[1:], False),
    ("a none among labels", [None] + EXPECTED[1:], [None] + EXPECTED[1:], False),
    ("not a list", "POSITIVE,NEGATIVE", EXPECTED, False),
    ("a dict", {"answers": EXPECTED}, EXPECTED, False),
    ("none", None, EXPECTED, False),
    ("a tuple is not calldata but compares by value", tuple(EXPECTED), EXPECTED, False),
]


@pytest.mark.parametrize("name,theirs,mine,agree", SAME, ids=[s[0] for s in SAME])
def test_same_answers(c, name, theirs, mine, agree):
    assert mod()._same_answers(theirs, list(mine), LABELS_, N) is agree


# ---- through the contract --------------------------------------------------------------------------------------------


def test_an_honest_run_is_accepted(c, vm):
    evaluated(c, vm)
    assert vm.run_validator() is True


def test_accepted_for_every_reply_shape(c, vm):
    for k, shape in enumerate(["object", "list", "wrapped", "bare"]):
        cid, _ = grading(c, vm, sponsor=P.extra[k])
        teach(vm, {GOOD: right()}, shape=shape)
        grade(c, vm, cid, 0)
        assert vm.run_validator() is True


def test_a_forged_perfect_score_is_rejected(c, vm):
    """The leader claims every answer right; the validator's own run of the policy gives something else."""
    evaluated(c, vm, {GOOD: wrong_at(0, 1)})
    assert vm.run_validator() is True  # the honest result matches the validator's own run
    assert vm.run_validator(leader_result=right()) is False


@pytest.mark.parametrize("position", range(N))
def test_any_single_flipped_answer_is_rejected(c, vm, position):
    evaluated(c, vm)
    assert vm.run_validator(leader_result=wrong_at(position)) is False


def test_the_same_score_by_other_items_is_rejected(c, vm):
    evaluated(c, vm, {GOOD: wrong_at(0)})
    assert vm.run_validator(leader_result=wrong_at(5)) is False


def test_a_validator_whose_model_answers_differently_disagrees(c, vm):
    evaluated(c, vm)
    teach(vm, {GOOD: wrong_at(3)})  # the validator's run differs in one label
    assert vm.run_validator() is False
    teach(vm, {GOOD: right()})
    assert vm.run_validator() is True


def test_a_validator_with_an_unusable_reply_disagrees(c, vm):
    evaluated(c, vm)
    vm.clear_mocks()
    vm.mock_llm(r"<policy>", "no idea, sorry")  # all unknown on the validator
    assert vm.run_validator() is False
    assert vm.run_validator(leader_result=["?"] * N) is True  # a leader that says the same thing is in agreement


@pytest.mark.parametrize(
    "forged",
    [[], EXPECTED[:-1], EXPECTED + ["POSITIVE"], "POSITIVE", None, 6, {"score": 6}, [1, 2, 3, 4, 5, 6], ["positive"] * N, ["BEST"] * N],
    ids=["empty", "short", "long", "text", "none", "number", "dict", "numbers", "lowercase", "unlisted"],
)
def test_malformed_leader_results_are_rejected(c, vm, forged):
    evaluated(c, vm)
    assert vm.run_validator(leader_result=forged) is False


def test_a_leader_error_is_rejected_when_the_validator_has_an_answer(c, vm):
    evaluated(c, vm)
    assert vm.run_validator(leader_error=Exception("The model gave no usable reply.")) is False
    assert vm.run_validator(leader_error=Exception("something else")) is False


def test_a_leader_that_failed_the_same_way_is_agreed_with(c, vm):
    evaluated(c, vm)
    vm.clear_mocks()
    vm.mock_llm(r"<policy>", json.dumps({"answers": []}))  # this validator's model call fails too
    assert vm.run_validator(leader_error=Exception("The model gave no usable reply.")) is True
    assert vm.run_validator(leader_error=Exception("A different failure.")) is False
    assert vm.run_validator(leader_result=EXPECTED) is False  # a leader that claims an answer the validator cannot reproduce


def test_the_validator_of_a_probe_and_a_consult_is_exact_too(c, vm):
    cid, _ = grading(c, vm)
    teach(vm, {GOOD: [r["label"] for r in PRACTICE]})
    act(vm, P.stranger)
    assert c.probe(cid, GOOD) == 2
    assert vm.run_validator() is True
    assert vm.run_validator(leader_result=["NEGATIVE", "NEGATIVE"]) is False
    standard_model(vm)
    grade(c, vm, cid, 0)
    grade(c, vm, cid, 1)
    assert settle(c, vm, cid) == 0
    teach(vm, {GOOD: ["POSITIVE"]})
    act(vm, P.stranger)
    assert c.consult(cid, "I loved this film a lot.") == "POSITIVE"
    assert vm.run_validator() is True
    assert vm.run_validator(leader_result=["NEGATIVE"]) is False
    assert vm.run_validator(leader_result=["?"]) is False


def test_every_validator_closure_can_be_pickled(c, vm):
    """check_pickling is on for the whole suite; this makes the intent explicit and exercises all three callers."""
    assert vm.check_pickling is True
    cid, _ = grading(c, vm)
    grade(c, vm, cid, 0)
    teach(vm, {GOOD: [r["label"] for r in PRACTICE]})
    act(vm, P.stranger)
    c.probe(cid, GOOD)


# ---- what the leader returns is what gets stored ------------------------------------------------------------------------


def test_the_stored_vector_is_the_leaders_exact_vector(c, vm):
    cid, _ = grading(c, vm)
    teach(vm, {GOOD: wrong_at(1, 4)})
    grade(c, vm, cid, 0)
    row = crow(c, cid)["entry_list"][0]
    assert row["answers"] == wrong_at(1, 4) and row["score"] == 4
    # the score is a pure function of the stored vector and the sealed labels
    assert row["score"] == sum(a == b for a, b in zip(row["answers"], EXPECTED))
