"""Random play. Whatever sequence of calls happens, in whatever order, the books balance, every refusal is a clean
UserError that changes nothing, and each finished contest has paid out exactly what it held."""

import collections
import json
import re
import os
import random

import pytest

from conftest import *

SEEDS = int(os.environ.get("FUZZ_SEEDS", "24"))
STEPS = int(os.environ.get("FUZZ_STEPS", "60"))

ACTORS = [P.sponsor, P.sponsor2, P.alice, P.bob, P.carol, P.dave, P.stranger] + P.extra[:3]
POLICIES = [f"Fuzz policy {i}: label every review with the feeling of its writer." for i in range(12)]
EXAMS = [EXAM, EXAM[:4], [EXAM[0], EXAM[2], EXAM[4], EXAM[1], EXAM[3]]]
STAKES = [STAKE, 3 * STAKE, 10**15]
PRIZES = [PRIZE, 7 * PRIZE + 3, 10**16]


ENDINGS = collections.Counter()  # across the parametrised runs: how contests ended, to show the fuzzer got everywhere
RUNS = [0]


def ending_of(row):
    if row["status"] == SETTLED:
        return "champion" if row["champion"] >= 0 else "unsolved"
    if row["status"] == VOIDED:
        note = row["ended_note"]
        return "cancelled" if note.startswith("Cancelled") else "lapsed" if "did not open" in note else "empty"
    return "open"


class Sim:
    def __init__(self, c, vm, seed):
        self.c, self.vm, self.rng = c, vm, random.Random(seed)
        self.now = 0
        self.secrets = {}  # (cid, actor) -> (policy, salt)
        self.exams = {}  # cid -> (items, salt)
        self.refused = 0
        self.done = 0
        self.refunded = collections.Counter()  # actor -> value of refused payable calls, credited back

    # -- plumbing
    def attempt(self, fn, *args, who, value=0):
        act(self.vm, who, value)
        before = fingerprint(self.c)
        paid_in = before_refund(self.c, who) if value else None
        try:
            out = fn(*args)
        except Exception as err:  # noqa: BLE001
            assert type(err).__name__ == "UserError", f"{fn.__name__}{args} raised {err!r}"
            self.vm.value = 0
            assert fingerprint(self.c) == before, f"{fn.__name__} refused but changed the contract"
            self.refused += 1
            return None
        self.vm.value = 0
        if value and out == -1:  # a refused payable call ends normally and owes the value back
            assert_refunded(self.c, who, value, paid_in)
            self.refused += 1
            self.refunded[who] += value
            return None
        self.done += 1
        return out

    def model(self, replies, texts):
        """Item i is answered with replies[i]; with no texts, every item gets the first reply."""
        self.vm.clear_mocks()
        if texts:
            for text, reply in zip(texts, replies):
                self.vm.mock_llm(r"<item>" + re.escape(clean(text)) + r"</item>", reply)
        else:
            self.vm.mock_llm(r"<policy>", replies[0])

    def llm(self, count, labels, texts=None):
        r = self.rng.random()
        if r < 0.25:
            replies = [fence(x) for x in labels[:count]]
        elif r < 0.65:
            flip = {"POSITIVE": "NEGATIVE", "NEGATIVE": "POSITIVE"}
            replies = [fence(flip[x] if self.rng.random() < 0.3 else x) for x in labels[:count]]
        elif r < 0.8:
            said = [self.rng.choice(["POSITIVE", "NEGATIVE", "?", "MAYBE"]) for _ in range(count)]
            shape = self.rng.choice(["list", "wrapped", "bare"])
            replies = [fence(x, shape) for x in said]
        elif r < 0.9:
            replies = ["I would rather not say."] * count
        else:
            replies = [json.dumps({"answers": []})] * count  # the model call itself fails
        self.model(replies, texts)

    def pick_contest(self):
        n = stats(self.c)["contests"]
        return self.rng.randrange(n) if n and self.rng.random() < 0.93 else n + self.rng.randrange(2)

    # -- guided play: push a random contest through its life, with mistakes and delays mixed in
    def jump(self, absolute_time, slack=(-1, 0, 0, 1, 7)):
        self.now = max(self.now, absolute_time - T0 + self.rng.choice(slack))
        at(self.vm, self.now)

    def open_one(self):
        rng = self.rng
        exam, salt, sponsor = rng.choice(EXAMS), rng.choice([SALT, SALT_2]), rng.choice(ACTORS)
        args = (
            TITLE, BRIEF, LABELS, json.dumps(PRACTICE), exam_commitment(sponsor, salt, exam), len(exam),
            rng.choice(STAKES), rng.choice([2, 3, 5, 10]),
            rng.choice([60, HOUR]), rng.choice([60, HOUR]), rng.choice([60, HOUR]), rng.choice([300, HOUR]),
        )
        cid = self.attempt(self.c.open_contest, *args, who=sponsor, value=rng.choice(PRIZES))
        if cid is not None:
            self.exams[cid] = (exam, salt)

    def guided(self):
        c, vm, rng = self.c, self.vm, self.rng
        total = stats(c)["contests"]
        if total == 0 or rng.random() < 0.08:
            return self.open_one()
        rows = [crow(c, i) for i in range(total)]
        live = [r for r in rows if r["status"] in (OPEN, GRADING)]
        r = rng.choice(live) if live and rng.random() < 0.9 else rng.choice(rows)
        cid, phase, sponsor = r["id"], r["phase"], bytes.fromhex(r["sponsor"][2:])
        if phase == "COMMIT":
            if r["entries"] == 0 and rng.random() < 0.15:
                self.attempt(c.cancel, cid, who=sponsor)
            elif r["entries"] < min(r["max_entries"], 3) or rng.random() < 0.2:
                who = rng.choice([a for a in ACTORS if a != sponsor])
                policy, salt = rng.choice(POLICIES), rng.choice([SALT, SALT_2])
                if self.attempt(c.commit, cid, policy_commitment(cid, who, salt, policy), who=who, value=int(r["stake"])) is not None:
                    self.secrets[(cid, who)] = (policy, salt)
            else:
                self.jump(r["commit_end"])
        elif phase == "REVEAL":
            pending = [k for k in self.secrets if k[0] == cid and not entry(c, cid, k[1])["revealed"]]
            if pending and rng.random() < 0.85:
                _, who = rng.choice(pending)
                policy, salt = self.secrets[(cid, who)]
                self.attempt(c.reveal, cid, policy, salt, who=who)
            else:
                self.jump(r["reveal_end"])
        elif phase == "EXAM":
            if rng.random() < 0.9:
                items, salt = self.exams[cid]
                self.attempt(c.reveal_exam, cid, json.dumps(items), salt, who=sponsor)
            else:
                self.jump(r["set_end"])
        elif phase in ("GRADING", "TIMEUP"):
            todo = [e["index"] for e in r["entry_list"] if e["revealed"] and not e["evaluated"]]
            if todo and phase == "GRADING" and rng.random() < 0.85:
                labels = [x["label"] for x in r["cases"]]
                self.llm_guided(len(labels), labels, [x["text"] for x in r["cases"]])
                self.attempt(c.evaluate, cid, rng.choice(todo), who=rng.choice(ACTORS))
            elif rng.random() < 0.8:
                self.attempt(c.settle, cid, who=rng.choice(ACTORS))
            else:
                self.jump(r["eval_end"])
        else:  # LAPSED, SETTLED, VOIDED
            roll = rng.random()
            if roll < 0.5:
                self.attempt(c.settle, cid, who=rng.choice(ACTORS))
            elif roll < 0.8:
                self.attempt(c.collect, who=rng.choice(ACTORS))
            else:
                self.llm(1, ["POSITIVE"])
                self.attempt(c.consult, cid, "A heartfelt, funny and generous film.", who=rng.choice(ACTORS))

    def llm_guided(self, count, labels, texts):
        r = self.rng.random()
        flip = {"POSITIVE": "NEGATIVE", "NEGATIVE": "POSITIVE"}
        if r < 0.45:
            replies = [fence(x) for x in labels]
        elif r < 0.75:
            k = self.rng.randrange(count)
            replies = [fence(flip[x] if i == k else x) for i, x in enumerate(labels)]
        elif r < 0.9:
            replies = [fence(flip[x] if self.rng.random() < 0.6 else x) for x in labels]
        elif r < 0.96:
            replies = ["I would rather not say."] * count
        else:
            replies = [json.dumps({"answers": []})] * count
        self.model(replies, texts)

    # -- steps
    def step(self):
        if self.rng.random() < 0.75:
            return self.guided()
        return self.chaos()

    def chaos(self):
        c, vm, rng = self.c, self.vm, self.rng
        kind = rng.choices(
            ["time", "open", "commit", "reveal", "exam", "grade", "settle", "collect", "cancel", "probe", "consult", "badcall"],
            weights=[8, 6, 14, 12, 8, 14, 10, 7, 2, 4, 4, 3],
        )[0]
        who = rng.choice(ACTORS)
        if kind == "time":
            self.now += rng.choice([0, 1, 30, 600, 3600])
            at(vm, self.now)
        elif kind == "open":
            exam = rng.choice(EXAMS)
            salt = rng.choice([SALT, SALT_2])
            sponsor = who
            commit = exam_commitment(sponsor, salt, exam)
            if rng.random() < 0.05:
                commit = "f" * 64  # a commitment nobody can open
            args = (
                TITLE, BRIEF, LABELS, json.dumps(PRACTICE), commit, len(exam) if rng.random() < 0.95 else 7,
                rng.choice(STAKES), rng.choice([2, 3, 5, 10]),
                rng.choice([60, HOUR, 4 * HOUR]), rng.choice([60, HOUR]), rng.choice([60, HOUR]), rng.choice([300, HOUR]),
            )
            cid = self.attempt(c.open_contest, *args, who=sponsor, value=rng.choice(PRIZES))
            if cid is not None:
                self.exams[cid] = (exam, salt)
        elif kind == "commit":
            cid = self.pick_contest()
            policy, salt = rng.choice(POLICIES), rng.choice([SALT, SALT_2])
            commitment = policy_commitment(cid, who, salt, policy)
            if rng.random() < 0.05:
                commitment = "0" * 64
            row = crow(c, cid)["stake"] if cid < stats(c)["contests"] else str(STAKE)
            value = int(row) if rng.random() < 0.95 else int(row) + 1
            if self.attempt(c.commit, cid, commitment, who=who, value=value) is not None:
                self.secrets[(cid, who)] = (policy, salt)
        elif kind == "reveal":
            cid = self.pick_contest()
            policy, salt = self.secrets.get((cid, who), (rng.choice(POLICIES), SALT))
            if rng.random() < 0.1:
                salt = SALT_2 if salt == SALT else SALT
            self.attempt(c.reveal, cid, policy, salt, who=who)
        elif kind == "exam":
            cid = self.pick_contest()
            items, salt = self.exams.get(cid, (EXAM, SALT))
            sponsor = bytes.fromhex(crow(c, cid)["sponsor"][2:]) if cid < stats(c)["contests"] and rng.random() < 0.9 else who
            self.attempt(c.reveal_exam, cid, json.dumps(items), salt, who=sponsor)
        elif kind == "grade":
            cid = self.pick_contest()
            if cid < stats(c)["contests"]:
                row = crow(c, cid)
                labels = [x["label"] for x in row["cases"]] or EXPECTED
                self.llm(len(labels), labels, [x["text"] for x in row["cases"]] or [x["text"] for x in EXAM])
                idx = rng.randrange(max(1, row["entries"] + 1))
            else:
                idx = 0
                self.llm(N, EXPECTED, [x["text"] for x in EXAM])
            self.attempt(c.evaluate, cid, idx, who=who)
        elif kind == "settle":
            self.attempt(c.settle, self.pick_contest(), who=who)
        elif kind == "collect":
            self.attempt(c.collect, who=who)
        elif kind == "cancel":
            cid = self.pick_contest()
            owner = bytes.fromhex(crow(c, cid)["sponsor"][2:]) if cid < stats(c)["contests"] else who
            self.attempt(c.cancel, cid, who=owner if rng.random() < 0.9 else who)
        elif kind == "probe":
            self.llm(len(PRACTICE), [x["label"] for x in PRACTICE], [x["text"] for x in PRACTICE])
            self.attempt(c.probe, self.pick_contest(), rng.choice(POLICIES), who=who)
        elif kind == "consult":
            self.llm(1, ["POSITIVE"])
            self.attempt(c.consult, self.pick_contest(), "A heartfelt, funny and generous film.", who=who)
        else:  # badcall: arguments that make no sense
            self.attempt(c.settle, rng.choice([-1, 10**6, 2**40]), who=who)
            self.attempt(c.evaluate, rng.choice([-1, 0, 10**6]), rng.choice([-5, 99]), who=who)


def check(c, sim):
    """Invariants that must hold after every single call."""
    b = books(c)
    assert b["ok"] is True, b
    s = stats(c)
    assert sum(credit(c, a) for a in ACTORS) == int(s["owed"])
    assert sum(v for _, v in Wire.sent) == int(s["paid"])
    locked = 0
    live = {}
    for cid in range(s["contests"]):
        r = crow(c, cid)
        entries = r["entry_list"]
        assert r["entries"] == len(entries) <= r["max_entries"]
        assert r["revealed"] == sum(e["revealed"] for e in entries)
        assert r["evaluated"] == sum(e["evaluated"] for e in entries)
        assert all(e["revealed"] or not e["evaluated"] for e in entries)
        if r["status"] in (SETTLED, VOIDED):
            assert r["held"] == "0" and r["phase"] == r["status"]
        else:
            assert int(r["held"]) == int(r["prize"]) + int(r["stake"]) * r["entries"]
            locked += int(r["held"])
            live[r["sponsor"]] = live.get(r["sponsor"], 0) + 1
        if not r["cases"]:
            assert r["baseline"] == 0 and r["pass_mark"] == 0 and r["set_at"] == 0
        if r["status"] in (GRADING, SETTLED):
            assert len(r["cases"]) == r["n_cases"] and r["pass_mark"] >= r["baseline"] + 1
        for e in entries:
            if e["evaluated"]:
                assert len(e["answers"]) == len(r["cases"])
                assert e["score"] == sum(a == k["label"] for a, k in zip(e["answers"], r["cases"]))
        if r["status"] == SETTLED:
            graded = [(-e["score"], e["plen"], e["index"]) for e in entries if e["evaluated"]]
            if graded and -min(graded)[0] >= r["pass_mark"]:
                assert r["champion"] == min(graded)[2]
            else:
                assert r["champion"] == -1
        else:
            assert r["champion"] == -1
    assert locked == int(s["locked"])
    for a in ACTORS:
        assert record(c, a)["live"] == live.get(hx(a), 0)


@pytest.mark.parametrize("seed", range(SEEDS))
def test_random_play(c, vm, ledger, seed):
    sim = Sim(c, vm, seed)
    for _ in range(STEPS):
        sim.step()
        check(c, sim)
    # wind everything down: far in the future every contest can be settled and every credit collected
    sim.now += 40 * DAY
    at(vm, sim.now)
    for cid in range(stats(c)["contests"]):
        if crow(c, cid)["status"] in (OPEN, GRADING):
            assert sim.attempt(c.settle, cid, who=P.stranger) is not None, crow(c, cid)
    check(c, sim)
    for a in ACTORS:
        if credit(c, a):
            collect(c, vm, a)
    s = stats(c)
    assert s["owed"] == "0" and s["locked"] == "0" and s["paid"] == s["deposited"]
    assert ledger.total() == int(s["deposited"])
    assert books(c)["ok"] is True
    for cid in range(s["contests"]):
        ENDINGS[ending_of(crow(c, cid))] += 1
    ENDINGS["graded"] += s["graded"]
    ENDINGS["reveals"] += s["reveals"]
    ENDINGS["probes"] += s["probes"]
    ENDINGS["consults"] += s["consults"]
    ENDINGS["refunds"] += sum(1 for v in sim.refunded.values() if v)
    RUNS[0] += 1


def test_zz_the_fuzzer_reached_every_ending():
    if RUNS[0] < SEEDS:
        pytest.skip("only meaningful after the whole random suite has run")
    print("\nfuzz endings:", dict(ENDINGS))
    for kind in ("champion", "unsolved", "lapsed", "empty", "cancelled", "graded", "reveals", "probes", "consults", "refunds"):
        assert ENDINGS[kind] > 0, f"the random suite never produced: {kind}"
    assert ENDINGS["open"] == 0
