"""The sponsor side and the entry rules: opening, cancelling, committing, revealing and opening the exam."""

import json

import pytest

from conftest import *

MIN_PRIZE, MAX_PRIZE = 10**16, 10**27
MIN_STAKE, MAX_STAKE = 10**15, 10**26


def raw_open(c, vm, args, sponsor=P.sponsor, value=PRIZE):
    act(vm, sponsor, value)
    try:
        return c.open_contest(*args)
    finally:
        vm.value = 0


def base_args(**over):
    a = dict(
        title=TITLE, brief=BRIEF, labels=LABELS, practice=json.dumps(PRACTICE), set_commit=exam_commitment(P.sponsor, SALT),
        n_cases=N, stake=STAKE, max_entries=5, commit_secs=HOUR, reveal_secs=HOUR, set_secs=HOUR, eval_secs=HOUR,
    )
    a.update(over)
    return list(a.values())


# ---- opening a contest -----------------------------------------------------------------------------------------------

OPEN_REFUSALS = [
    ("prize too small", dict(), MIN_PRIZE - 1, "The prize must be between"),
    ("prize too large", dict(), MAX_PRIZE + 1, "The prize must be between"),
    ("no prize", dict(), 0, "The prize must be between"),
    ("title too short", dict(title="ab"), PRIZE, "The title needs"),
    ("title too long", dict(title="x" * 61), PRIZE, "The title needs"),
    ("title blank", dict(title="  \u200b \n "), PRIZE, "The title needs"),
    ("brief too short", dict(brief="too short"), PRIZE, "The brief needs"),
    ("brief too long", dict(brief="y" * 501), PRIZE, "The brief needs"),
    ("title is not text", dict(title=5), PRIZE, None),
    ("one label", dict(labels="POSITIVE"), PRIZE, "Use between 2 and 6 labels."),
    ("seven labels", dict(labels="A,B,C,D,E,F,G"), PRIZE, "Use between 2 and 6 labels."),
    ("repeated label", dict(labels="POSITIVE,positive"), PRIZE, "Labels must be distinct."),
    ("label starting with a digit", dict(labels="POSITIVE,1BAD"), PRIZE, "A label starts with a letter"),
    ("label with a space inside", dict(labels="POSITIVE,VERY BAD"), PRIZE, "A label starts with a letter"),
    ("empty label", dict(labels="POSITIVE,,NEGATIVE"), PRIZE, "A label starts with a letter"),
    ("label too long", dict(labels="POSITIVE,ABCDEFGHIJKLMNOPQ"), PRIZE, "A label starts with a letter"),
    ("label list too long", dict(labels="A" * 121), PRIZE, "Labels must be a short"),
    ("practice not json", dict(practice="not json"), PRIZE, "not valid JSON"),
    ("practice one item", dict(practice=json.dumps(PRACTICE[:1])), PRIZE, "Provide between 2 and 4 items."),
    ("practice five items", dict(practice=json.dumps([{"text": f"Practice review number {i} is here.", "label": "POSITIVE"} for i in range(5)])), PRIZE, "Provide between 2 and 4 items."),
    ("practice not a list", dict(practice=json.dumps({"text": "x"})), PRIZE, "Provide between 2 and 4 items."),
    ("practice extra key", dict(practice=json.dumps([dict(r, note="x") for r in PRACTICE])), PRIZE, "exactly"),
    ("practice missing key", dict(practice=json.dumps([{"text": r["text"]} for r in PRACTICE])), PRIZE, "exactly"),
    ("practice row not an object", dict(practice=json.dumps(["a", "b"])), PRIZE, "exactly"),
    ("practice text not a string", dict(practice=json.dumps([{"text": 5, "label": "POSITIVE"}, PRACTICE[1]])), PRIZE, "must be strings"),
    ("practice text too short", dict(practice=json.dumps([{"text": "short", "label": "POSITIVE"}, PRACTICE[1]])), PRIZE, "8 to 280"),
    ("practice text too long", dict(practice=json.dumps([{"text": "z" * 281, "label": "POSITIVE"}, PRACTICE[1]])), PRIZE, "8 to 280"),
    ("practice label unknown", dict(practice=json.dumps([{"text": PRACTICE[0]["text"], "label": "NEUTRAL"}, PRACTICE[1]])), PRIZE, "not in the label list"),
    ("practice duplicates", dict(practice=json.dumps([PRACTICE[0], dict(PRACTICE[0], text=PRACTICE[0]["text"].upper())])), PRIZE, "must be distinct"),
    ("practice blob too large", dict(practice="[" + " " * 36001 + "]"), PRIZE, "missing or too large"),
    ("commitment not hex", dict(set_commit="z" * 64), PRIZE, "64 lower-case hex"),
    ("commitment too short", dict(set_commit="ab" * 31), PRIZE, "64 lower-case hex"),
    ("commitment with prefix", dict(set_commit="0x" + "ab" * 32), PRIZE, "64 lower-case hex"),
    ("too few cases", dict(n_cases=3), PRIZE, "between 4 and 10"),
    ("too many cases", dict(n_cases=11), PRIZE, "between 4 and 10"),
    ("stake too small", dict(stake=MIN_STAKE - 1), PRIZE, "entry stake must be between"),
    ("stake too large", dict(stake=MAX_STAKE + 1), PRIZE, "entry stake must be between"),
    ("one entry", dict(max_entries=1), PRIZE, "between 2 and 10 entries"),
    ("eleven entries", dict(max_entries=11), PRIZE, "between 2 and 10 entries"),
    ("commit window too short", dict(commit_secs=59), PRIZE, "commit, reveal and exam windows"),
    ("reveal window too short", dict(reveal_secs=59), PRIZE, "commit, reveal and exam windows"),
    ("exam window too short", dict(set_secs=59), PRIZE, "commit, reveal and exam windows"),
    ("grading window too short", dict(eval_secs=299), PRIZE, "The grading window lasts"),
    ("grading window far too short", dict(eval_secs=0), PRIZE, "The grading window lasts"),
    ("commit window too long", dict(commit_secs=14 * DAY + 1), PRIZE, "commit, reveal and exam windows"),
    ("exam window too long", dict(set_secs=14 * DAY + 1), PRIZE, "commit, reveal and exam windows"),
    ("grading window too long", dict(eval_secs=14 * DAY + 1), PRIZE, "The grading window lasts"),
]


@pytest.mark.parametrize("name,over,value,msg", OPEN_REFUSALS, ids=[r[0] for r in OPEN_REFUSALS])
def test_open_refusals(c, vm, name, over, value, msg):
    refuse(c, vm, msg, c.open_contest, *base_args(**over), who=P.sponsor, value=value)
    assert stats(c)["contests"] == 0


def test_open_accepts_the_limits(c, vm):
    cid = raw_open(c, vm, base_args(title="abc", stake=MIN_STAKE, max_entries=2, commit_secs=60, reveal_secs=60, set_secs=60, eval_secs=300, n_cases=4), value=MIN_PRIZE)
    assert cid == 0
    cid = raw_open(c, vm, base_args(title="t" * 60, stake=MAX_STAKE, max_entries=10, commit_secs=14 * DAY, reveal_secs=14 * DAY, set_secs=14 * DAY, eval_secs=14 * DAY, n_cases=10), value=MAX_PRIZE, sponsor=P.sponsor2)
    assert cid == 1
    assert books(c)["ok"] is True


def test_open_normalises_text_and_labels(c, vm):
    cid = raw_open(
        c, vm,
        base_args(title="  <b>Spaced</b>\n title  ", brief="  line one\n\tline <two> of the brief goes on here  ", labels=" positive , negative ",
                  set_commit=exam_commitment(P.sponsor, SALT).upper()),
    )
    row = crow(c, cid)
    assert row["labels"] == ["POSITIVE", "NEGATIVE"]
    assert "<" not in row["title"] and ">" not in row["title"] and "  " not in row["title"]
    assert row["title"] == "‹b›Spaced‹/b› title"
    assert "<" not in row["brief"] and "\n" not in row["brief"] and "\t" not in row["brief"]
    assert row["set_commit"] == exam_commitment(P.sponsor, SALT)  # stored lower-case


def test_open_hides_zero_width_characters(c, vm):
    cid = raw_open(c, vm, base_args(title="Sen​timent⁠ sort﻿ing"))
    assert crow(c, cid)["title"] == "Sentiment sorting"


def test_open_practice_is_cleaned_and_public(c, vm):
    cid = open_contest(c, vm, practice=[{"text": "  Great <i>film</i>,   loved it.  ", "label": "positive"}, PRACTICE[1]])
    assert crow(c, cid)["practice"][0] == {"text": "Great ‹i›film‹/i›, loved it.", "label": "POSITIVE"}


def test_ids_and_listing(c, vm):
    a = open_contest(c, vm)
    b = open_contest(c, vm, sponsor=P.sponsor2)
    d = open_contest(c, vm)
    assert (a, b, d) == (0, 1, 2)
    listing = json.loads(c.list_contests(0, 10))
    assert listing["total"] == 3 and [r["id"] for r in listing["contests"]] == [2, 1, 0]
    assert [r["id"] for r in json.loads(c.list_contests(1, 1))["contests"]] == [1]
    assert json.loads(c.list_contests(5, 10))["contests"] == []
    assert json.loads(c.list_contests(-1, 10))["contests"] == []
    assert json.loads(c.list_contests(0, 0))["contests"] == []
    assert json.loads(c.contests_of(hx(P.sponsor))) == [0, 2]
    assert json.loads(c.contests_of(hx(P.sponsor2))) == [1]
    assert json.loads(c.contests_of(hx(P.stranger))) == []
    assert "cases" not in json.loads(c.list_contests(0, 1))["contests"][0]


def test_listing_is_capped_at_fifty(c, vm):
    for _ in range(3):
        for i in range(20):
            open_contest(c, vm, sponsor=P.extra[i], prize=MIN_PRIZE)
    assert stats(c)["contests"] == 60
    page = json.loads(c.list_contests(0, 500))
    assert page["total"] == 60 and len(page["contests"]) == 50
    assert page["contests"][0]["id"] == 59 and page["contests"][-1]["id"] == 10
    assert [r["id"] for r in json.loads(c.list_contests(50, 500))["contests"]] == list(range(9, -1, -1))


def test_live_limit_per_sponsor(c, vm):
    ids = [open_contest(c, vm) for _ in range(4)]
    args = base_args()
    refuse(c, vm, "Finish one of your open contests first.", c.open_contest, *args, who=P.sponsor, value=PRIZE)
    assert record(c, P.sponsor)["live"] == 4
    # another sponsor is unaffected
    open_contest(c, vm, sponsor=P.sponsor2)
    # cancelling one frees a place
    act(vm, P.sponsor)
    c.cancel(ids[0])
    assert record(c, P.sponsor)["live"] == 3
    open_contest(c, vm)
    assert record(c, P.sponsor) == {"hosted": 5, "lapsed": 0, "entered": 0, "won": 0, "live": 4}


def test_phase_and_clock(c, vm):
    cid = open_contest(c, vm)
    for offset, phase in [(0, "COMMIT"), (COMMIT_END - 1, "COMMIT"), (COMMIT_END, "REVEAL"), (REVEAL_END - 1, "REVEAL"),
                          (REVEAL_END, "EXAM"), (SET_END - 1, "EXAM"), (SET_END, "LAPSED"), (SET_END + 99999, "LAPSED")]:
        at(vm, offset)
        assert crow(c, cid)["phase"] == phase, offset


# ---- cancelling ------------------------------------------------------------------------------------------------------


def test_cancel_refunds_the_prize(c, vm):
    cid = open_contest(c, vm)
    act(vm, P.sponsor)
    c.cancel(cid)
    row = crow(c, cid)
    assert row["status"] == VOIDED and row["held"] == "0" and row["ended_note"].startswith("Cancelled")
    assert credit(c, P.sponsor) == PRIZE
    assert books(c)["ok"] is True
    assert stats(c)["voided"] == 1
    assert record(c, P.sponsor)["live"] == 0


def test_cancel_rules(c, vm):
    cid = open_contest(c, vm)
    refuse(c, vm, "Only the sponsor can cancel.", c.cancel, cid, who=P.stranger)
    refuse(c, vm, "Unknown contest.", c.cancel, 9, who=P.sponsor)
    refuse(c, vm, "Unknown contest.", c.cancel, -1, who=P.sponsor)
    join(c, vm, cid, P.alice)
    refuse(c, vm, "Only a contest without entries", c.cancel, cid, who=P.sponsor)


def test_cancel_only_once_and_not_after_the_end(c, vm):
    cid = open_contest(c, vm)
    act(vm, P.sponsor)
    c.cancel(cid)
    refuse(c, vm, "Only a contest without entries", c.cancel, cid, who=P.sponsor)
    refuse(c, vm, "The commit window is closed.", c.commit, cid, "a" * 64, who=P.alice, value=STAKE)


# ---- committing ------------------------------------------------------------------------------------------------------


def test_commit_records_the_entry(c, vm):
    cid = open_contest(c, vm)
    at(vm, 5)
    assert join(c, vm, cid, P.alice) == 0
    assert join(c, vm, cid, P.bob, OKAY) == 1
    e = entry(c, cid, P.alice)
    assert e["owner"] == hx(P.alice) and e["index"] == 0 and e["revealed"] is False and e["policy"] == ""
    assert e["commitment"] == policy_commitment(cid, P.alice, SALT, GOOD) and e["committed_at"] == T0 + 5
    assert entry(c, cid, P.stranger) is None
    row = crow(c, cid)
    assert row["entries"] == 2 and row["held"] == str(PRIZE + 2 * STAKE)
    assert books(c)["ok"] is True
    assert record(c, P.alice)["entered"] == 1
    assert stats(c)["entries"] == 2


def test_commit_window_edges(c, vm):
    cid = open_contest(c, vm)
    at(vm, COMMIT_END - 1)
    join(c, vm, cid, P.alice)
    at(vm, COMMIT_END)
    refuse(c, vm, "The commit window is closed.", c.commit, cid, policy_commitment(cid, P.bob, SALT, GOOD), who=P.bob, value=STAKE)


def test_commit_refusals(c, vm):
    cid = open_contest(c, vm, max_entries=2)
    good = policy_commitment(cid, P.alice, SALT, GOOD)
    refuse(c, vm, "Unknown contest.", c.commit, 7, good, who=P.alice, value=STAKE)
    refuse(c, vm, "sponsor cannot enter", c.commit, cid, good, who=P.sponsor, value=STAKE)
    refuse(c, vm, "exactly the entry stake", c.commit, cid, good, who=P.alice, value=STAKE - 1)
    refuse(c, vm, "exactly the entry stake", c.commit, cid, good, who=P.alice, value=STAKE + 1)
    refuse(c, vm, "exactly the entry stake", c.commit, cid, good, who=P.alice, value=0)
    refuse(c, vm, "64 lower-case hex", c.commit, cid, "xyz", who=P.alice, value=STAKE)
    refuse(c, vm, "64 lower-case hex", c.commit, cid, "a" * 63, who=P.alice, value=STAKE)
    refuse(c, vm, "64 lower-case hex", c.commit, cid, "0x" + "a" * 62, who=P.alice, value=STAKE)
    join(c, vm, cid, P.alice)
    refuse(c, vm, "already entered", c.commit, cid, policy_commitment(cid, P.alice, SALT_2, BEST), who=P.alice, value=STAKE)
    join(c, vm, cid, P.bob, OKAY)
    refuse(c, vm, "contest is full", c.commit, cid, policy_commitment(cid, P.carol, SALT, GOOD), who=P.carol, value=STAKE)


def test_commit_accepts_upper_case_hex_but_stores_lower(c, vm):
    cid = open_contest(c, vm)
    join(c, vm, cid, P.alice, commitment=policy_commitment(cid, P.alice, SALT, GOOD).upper())
    assert entry(c, cid, P.alice)["commitment"] == policy_commitment(cid, P.alice, SALT, GOOD)



def test_commit_is_not_possible_after_a_void(c, vm):
    cid = open_contest(c, vm)
    at(vm, REVEAL_END)
    settle(c, vm, cid)
    assert crow(c, cid)["status"] == VOIDED
    refuse(c, vm, "The commit window is closed.", c.commit, cid, "a" * 64, who=P.alice, value=STAKE)


# ---- revealing a policy ----------------------------------------------------------------------------------------------


def test_reveal_stores_the_policy(c, vm):
    cid, players = scene(c, vm)
    at(vm, COMMIT_END + 100)
    assert show(c, vm, cid, P.alice, GOOD, SALT) == 0
    e = entry(c, cid, P.alice)
    assert e["revealed"] is True and e["policy"] == GOOD and e["plen"] == len(GOOD) and e["revealed_at"] == T0 + COMMIT_END + 100
    assert crow(c, cid)["revealed"] == 1
    assert stats(c)["reveals"] == 1
    # a policy is hidden from everybody until its owner reveals it
    assert entry(c, cid, P.bob)["policy"] == ""
    assert [x["policy"] for x in crow(c, cid)["entry_list"]] == [GOOD, ""]


def test_reveal_window_edges(c, vm):
    cid = open_contest(c, vm)
    at(vm, 10)
    join(c, vm, cid, P.alice)
    join(c, vm, cid, P.bob, OKAY)
    at(vm, COMMIT_END - 1)
    refuse(c, vm, "reveal window is not open", c.reveal, cid, GOOD, SALT, who=P.alice)
    at(vm, COMMIT_END)
    show(c, vm, cid, P.alice, GOOD)
    at(vm, REVEAL_END - 1)
    show(c, vm, cid, P.bob, OKAY)
    cid2 = open_contest(c, vm, sponsor=P.sponsor2)  # a second contest, to show the edge on its own clock
    assert cid2 == 1


def test_reveal_after_the_window_is_refused(c, vm):
    cid, _ = scene(c, vm)
    at(vm, REVEAL_END)
    refuse(c, vm, "reveal window is not open", c.reveal, cid, GOOD, SALT, who=P.alice)
    at(vm, REVEAL_END + 5000)
    refuse(c, vm, "reveal window is not open", c.reveal, cid, GOOD, SALT, who=P.alice)


def test_reveal_refusals(c, vm):
    cid, _ = scene(c, vm)
    refuse(c, vm, "Unknown contest.", c.reveal, 4, GOOD, SALT, who=P.alice)
    refuse(c, vm, "no entry in this contest", c.reveal, cid, GOOD, SALT, who=P.stranger)
    refuse(c, vm, "no entry in this contest", c.reveal, cid, GOOD, SALT, who=P.sponsor)
    refuse(c, vm, "do not match your commitment", c.reveal, cid, GOOD, SALT_2, who=P.alice)
    refuse(c, vm, "do not match your commitment", c.reveal, cid, GOOD + " ", SALT, who=P.bob)
    refuse(c, vm, "do not match your commitment", c.reveal, cid, BEST, SALT, who=P.alice)
    refuse(c, vm, "A salt is", c.reveal, cid, GOOD, "short", who=P.alice)
    refuse(c, vm, "A salt is", c.reveal, cid, GOOD, "has spaces in it", who=P.alice)
    refuse(c, vm, "A salt is", c.reveal, cid, GOOD, "x" * 65, who=P.alice)
    refuse(c, vm, "A salt is", c.reveal, cid, GOOD, 12345678, who=P.alice)
    refuse(c, vm, "A policy needs", c.reveal, cid, "tiny", SALT, who=P.alice)
    refuse(c, vm, "A policy needs", c.reveal, cid, "p" * 801, SALT, who=P.alice)
    refuse(c, vm, "A policy needs", c.reveal, cid, "p" * 4000, SALT, who=P.alice)
    show(c, vm, cid, P.alice, GOOD, SALT)
    refuse(c, vm, "already revealed", c.reveal, cid, GOOD, SALT, who=P.alice)


def test_a_commitment_binds_the_sender(c, vm):
    """Bob cannot reveal Alice's policy under Alice's commitment, nor claim it for himself."""
    cid, _ = scene(c, vm, [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT_2)])
    show(c, vm, cid, P.alice, GOOD, SALT)
    # the policy and salt are public now; Bob tries to reveal them as his own entry
    refuse(c, vm, "do not match your commitment", c.reveal, cid, GOOD, SALT, who=P.bob)
    assert entry(c, cid, P.bob)["revealed"] is False


def test_a_commitment_is_bound_to_the_contest(c, vm):
    a = open_contest(c, vm)
    b = open_contest(c, vm, sponsor=P.sponsor2)
    at(vm, 10)
    join(c, vm, a, P.alice, GOOD, SALT)
    join(c, vm, b, P.alice, commitment=policy_commitment(a, P.alice, SALT, GOOD))  # replayed from contest a
    at(vm, COMMIT_END + 1)
    show(c, vm, a, P.alice, GOOD, SALT)
    refuse(c, vm, "do not match your commitment", c.reveal, b, GOOD, SALT, who=P.alice)


def test_a_copied_commitment_is_useless_and_costs_its_stake(c, vm):
    """Bob copies Alice's commitment string. It is bound to Alice's address, so Bob can never reveal it."""
    cid = open_contest(c, vm)
    at(vm, 5)
    join(c, vm, cid, P.alice)
    join(c, vm, cid, P.bob, commitment=entry(c, cid, P.alice)["commitment"])
    at(vm, COMMIT_END + 5)
    show(c, vm, cid, P.alice, GOOD, SALT)
    # Alice's policy is public now; Bob tries every way to reveal it as his own
    refuse(c, vm, "do not match your commitment", c.reveal, cid, GOOD, SALT, who=P.bob)
    assert entry(c, cid, P.bob)["revealed"] is False
    # the sponsor never opens the exam: Bob's stake is forfeited into the pool, not refunded
    at(vm, SET_END)
    settle(c, vm, cid)
    assert credit(c, P.bob) == 0 and credit(c, P.alice) == STAKE + PRIZE + STAKE
    assert books(c)["ok"] is True


def test_commitment_view_matches_an_independent_hash(c, vm):
    cid = open_contest(c, vm)
    assert c.commitment_of(cid, hx(P.alice), GOOD, SALT) == policy_commitment(cid, P.alice, SALT, GOOD)
    # the view cleans the policy exactly as reveal does
    assert c.commitment_of(cid, hx(P.alice), "  " + GOOD.replace(" ", "   ") + "\n", SALT) == policy_commitment(cid, P.alice, SALT, GOOD)
    assert c.commitment_of(cid, hx(P.alice), "Do <b>this</b> carefully, label every review.", SALT) == policy_commitment(
        cid, P.alice, SALT, "Do ‹b›this‹/b› carefully, label every review."
    )
    assert c.commitment_of(cid, hx(P.alice).upper().replace("0X", "0x"), GOOD, SALT) == policy_commitment(cid, P.alice, SALT, GOOD)
    with vm.expect_revert("not a valid address"):
        c.commitment_of(cid, "0x1234", GOOD, SALT)


def test_messy_policy_reveals_with_the_clean_commitment(c, vm):
    messy = "  Label   each review\n\tPOSITIVE or NEGATIVE <b>carefully</b>​.  "
    clean = "Label each review POSITIVE or NEGATIVE ‹b›carefully‹/b›."
    cid = open_contest(c, vm)
    at(vm, 5)
    join(c, vm, cid, P.alice, commitment=c.commitment_of(cid, hx(P.alice), messy, SALT))
    at(vm, COMMIT_END + 1)
    show(c, vm, cid, P.alice, messy, SALT)
    assert entry(c, cid, P.alice)["policy"] == clean


# ---- opening the exam ------------------------------------------------------------------------------------------------


def test_exam_opens_and_is_stored(c, vm):
    cid, _ = revealed(c, vm)
    at(vm, REVEAL_END + 50)
    assert open_exam(c, vm, cid) == BASELINE
    row = crow(c, cid)
    assert row["status"] == GRADING and row["phase"] == "GRADING"
    assert row["baseline"] == BASELINE and row["pass_mark"] == 5 and row["set_at"] == T0 + REVEAL_END + 50 and row["eval_end"] == T0 + REVEAL_END + 50 + HOUR
    assert row["cases"] == EXAM


def test_exam_window_edges(c, vm):
    cid, _ = scene(c, vm)
    show(c, vm, cid, P.alice)
    at(vm, REVEAL_END - 1)
    refuse(c, vm, "can only be opened after", c.reveal_exam, cid, json.dumps(EXAM), SALT, who=P.sponsor)
    at(vm, SET_END)
    refuse(c, vm, "can only be opened after", c.reveal_exam, cid, json.dumps(EXAM), SALT, who=P.sponsor)
    at(vm, REVEAL_END)
    open_exam(c, vm, cid)


def test_exam_last_second(c, vm):
    cid, _ = revealed(c, vm)
    at(vm, SET_END - 1)
    open_exam(c, vm, cid)
    assert crow(c, cid)["eval_end"] == T0 + SET_END - 1 + HOUR


def test_exam_refusals(c, vm):
    cid, _ = revealed(c, vm)
    ok = json.dumps(EXAM)
    refuse(c, vm, "Unknown contest.", c.reveal_exam, 3, ok, SALT, who=P.sponsor)
    refuse(c, vm, "Only the sponsor", c.reveal_exam, cid, ok, SALT, who=P.alice)
    refuse(c, vm, "Only the sponsor", c.reveal_exam, cid, ok, SALT, who=P.stranger)
    refuse(c, vm, "A salt is", c.reveal_exam, cid, ok, "bad", who=P.sponsor)
    refuse(c, vm, "do not match the commitment", c.reveal_exam, cid, ok, SALT_2, who=P.sponsor)
    swapped = [EXAM[0], EXAM[2], EXAM[1]] + EXAM[3:]
    refuse(c, vm, "do not match the commitment", c.reveal_exam, cid, json.dumps(swapped), SALT, who=P.sponsor)
    changed = [dict(EXAM[0], text=EXAM[0]["text"] + "!")] + EXAM[1:]
    refuse(c, vm, "do not match the commitment", c.reveal_exam, cid, json.dumps(changed), SALT, who=P.sponsor)
    relabelled = [dict(EXAM[0], label="NEGATIVE"), dict(EXAM[1], label="POSITIVE")] + EXAM[2:]
    refuse(c, vm, "do not match the commitment", c.reveal_exam, cid, json.dumps(relabelled), SALT, who=P.sponsor)
    refuse(c, vm, "Provide between 6 and 6 items.", c.reveal_exam, cid, json.dumps(EXAM[:5]), SALT, who=P.sponsor)
    refuse(c, vm, "Provide between 6 and 6 items.", c.reveal_exam, cid, json.dumps(EXAM + [EXAM[0]]), SALT, who=P.sponsor)
    refuse(c, vm, "not valid JSON", c.reveal_exam, cid, "[oops", SALT, who=P.sponsor)
    open_exam(c, vm, cid)
    refuse(c, vm, "can only be opened after", c.reveal_exam, cid, ok, SALT, who=P.sponsor)


def test_exam_is_refused_before_anyone_revealed(c, vm):
    cid, _ = scene(c, vm)
    at(vm, REVEAL_END + 1)
    refuse(c, vm, "Nobody revealed a policy", c.reveal_exam, cid, json.dumps(EXAM), SALT, who=P.sponsor)


_counter = [0]


def _sealed(c, vm, items, **kw):
    """A contest (fresh sponsor each time) whose sponsor sealed `items` as the exam; one policy revealed; exam window open.

    Returns (contest id, sponsor address)."""
    sponsor = P.extra[_counter[0] % len(P.extra)]
    _counter[0] += 1
    cid, _ = revealed(c, vm, [(P.alice, GOOD, SALT)], sponsor=sponsor, exam=items, n_cases=len(items), **kw)
    return cid, sponsor


def test_exam_balance_rules(c, vm):
    # five of one label and one of the other
    lopsided = [EXAM[0], dict(EXAM[1], label="POSITIVE"), EXAM[2], dict(EXAM[3], label="POSITIVE"), EXAM[4], EXAM[5]]
    cid, sp = _sealed(c, vm, lopsided)
    refuse(c, vm, "more than half", c.reveal_exam, cid, json.dumps(lopsided), SALT, who=sp)

    onesided = [dict(r, label="POSITIVE") for r in EXAM]
    cid, sp = _sealed(c, vm, onesided)
    refuse(c, vm, "at least two different labels", c.reveal_exam, cid, json.dumps(onesided), SALT, who=sp)


def test_exam_balance_edges(c, vm):
    # four items, two and two: baseline 2
    four = [EXAM[0], EXAM[1], EXAM[2], EXAM[3]]
    cid, sp = _sealed(c, vm, four)
    assert open_exam(c, vm, cid, sponsor=sp, exam=four) == 2

    # five items, three and two: allowed, baseline 3 (the larger half)
    five = [EXAM[0], EXAM[2], EXAM[4], EXAM[1], EXAM[3]]
    cid, sp = _sealed(c, vm, five)
    assert open_exam(c, vm, cid, sponsor=sp, exam=five) == 3

    # five items, four and one: refused
    skew = [EXAM[0], EXAM[2], EXAM[4], dict(EXAM[1], label="POSITIVE"), EXAM[3]]
    cid, sp = _sealed(c, vm, skew)
    refuse(c, vm, "more than half", c.reveal_exam, cid, json.dumps(skew), SALT, who=sp)

    # ten items, five and five: allowed
    ten = [{"text": f"A positive review number {i} for the exam.", "label": "POSITIVE"} for i in range(5)] + [
        {"text": f"A negative review number {i} for the exam.", "label": "NEGATIVE"} for i in range(5)
    ]
    cid, sp = _sealed(c, vm, ten)
    assert open_exam(c, vm, cid, sponsor=sp, exam=ten) == 5

    # seven items, four and three: allowed; five and two: refused
    seven = [{"text": f"A positive review number {i} for the exam.", "label": "POSITIVE"} for i in range(4)] + [
        {"text": f"A negative review number {i} for the exam.", "label": "NEGATIVE"} for i in range(3)
    ]
    cid, sp = _sealed(c, vm, seven)
    assert open_exam(c, vm, cid, sponsor=sp, exam=seven) == 4
    seven_bad = [dict(r) for r in seven]
    seven_bad[4]["label"] = "POSITIVE"
    cid, sp = _sealed(c, vm, seven_bad)
    refuse(c, vm, "more than half", c.reveal_exam, cid, json.dumps(seven_bad), SALT, who=sp)


def test_exam_three_labels(c, vm):
    labels = "POSITIVE,NEGATIVE,MIXED"
    items = EXAM[:4] + [{"text": "Some good bits, some bad bits, overall a shrug.", "label": "MIXED"}, {"text": "Great acting but the ending drags badly.", "label": "MIXED"}]
    cid, sp = _sealed(c, vm, items, labels=labels)
    assert open_exam(c, vm, cid, sponsor=sp, exam=items) == 2


def test_exam_item_rules(c, vm):
    dup = EXAM[:5] + [dict(EXAM[0], text=EXAM[0]["text"].upper(), label="NEGATIVE")]
    cid, sp = _sealed(c, vm, dup)
    refuse(c, vm, "must be distinct", c.reveal_exam, cid, json.dumps(dup), SALT, who=sp)

    leak = EXAM[:5] + [dict(PRACTICE[1])]
    cid, sp = _sealed(c, vm, leak)
    refuse(c, vm, "repeats a practice item", c.reveal_exam, cid, json.dumps(leak), SALT, who=sp)

    # a practice item with different spacing and case is still the same item
    leak2 = EXAM[:5] + [{"text": "  a DULL,   tedious mess that wasted my evening. ", "label": "NEGATIVE"}]
    cid, sp = _sealed(c, vm, leak2)
    refuse(c, vm, "repeats a practice item", c.reveal_exam, cid, json.dumps(leak2), SALT, who=sp)

    alien = EXAM[:5] + [{"text": "A review that carries an unknown label.", "label": "NEUTRAL"}]
    cid, sp = _sealed(c, vm, alien)
    refuse(c, vm, "not in the label list", c.reveal_exam, cid, json.dumps(alien), SALT, who=sp)

    extra = [dict(r, id=1) for r in EXAM]
    cid, sp = _sealed(c, vm, extra)
    refuse(c, vm, "exactly", c.reveal_exam, cid, json.dumps(extra), SALT, who=sp)


def test_exam_commitment_view_matches_an_independent_hash(c, vm):
    assert c.set_commitment_of(hx(P.sponsor), LABELS, json.dumps(EXAM), SALT) == exam_commitment(P.sponsor, SALT)
    padded = [dict(r, text="  " + r["text"].replace(" ", "  ") + " ") for r in EXAM]
    assert c.set_commitment_of(hx(P.sponsor), LABELS, json.dumps(padded), SALT) == exam_commitment(P.sponsor, SALT)
    other = c.set_commitment_of(hx(P.sponsor2), LABELS, json.dumps(EXAM), SALT)
    assert other != exam_commitment(P.sponsor, SALT)  # bound to the sponsor
    with vm.expect_revert("A salt is"):
        c.set_commitment_of(hx(P.sponsor), LABELS, json.dumps(EXAM), "x")


def test_non_ascii_exam_survives_the_commitment(c, vm):
    items = [dict(r) for r in EXAM]
    items[0] = {"text": "Une belle surprise — j'ai adoré chaque scène, vraiment.", "label": "POSITIVE"}
    items[1] = {"text": "一部令人失望的电影，太无聊了。", "label": "NEGATIVE"}
    cid, sp = _sealed(c, vm, items)
    assert open_exam(c, vm, cid, sponsor=sp, exam=items) == 3
    assert crow(c, cid)["cases"][1]["text"] == items[1]["text"]


def test_check_set_view(c, vm):
    ok = json.loads(c.check_set(LABELS, json.dumps(EXAM), json.dumps(PRACTICE)))
    assert ok == {"ok": True, "reason": "", "count": N, "baseline": BASELINE}
    bad = json.loads(c.check_set(LABELS, json.dumps([dict(r, label="POSITIVE") for r in EXAM]), ""))
    assert bad["ok"] is False and "two different labels" in bad["reason"]
    bad = json.loads(c.check_set(LABELS, json.dumps(EXAM[:2]), ""))
    assert bad["ok"] is False and "between 4 and 10" in bad["reason"]
    bad = json.loads(c.check_set("ONE", json.dumps(EXAM), ""))
    assert bad["ok"] is False and "labels" in bad["reason"].lower()
    bad = json.loads(c.check_set(LABELS, "nope", ""))
    assert bad["ok"] is False


def test_preview_shows_the_exact_prompt(c, vm):
    cid = open_contest(c, vm)
    for i, row in enumerate(PRACTICE):
        text = c.preview(cid, GOOD, i)
        assert text == mod()._item_prompt(GOOD, ["POSITIVE", "NEGATIVE"], row["text"])
        assert "blind prompt exam" in text and f"<policy>{GOOD}</policy>\n<item>{row['text']}</item>" in text
        assert "Allowed labels: POSITIVE, NEGATIVE" in text
        assert BRIEF not in text  # the brief is for people; the model never sees it
    for bad in (-1, len(PRACTICE)):
        with pytest.raises(Exception, match="Unknown practice item"):
            c.preview(cid, GOOD, bad)
