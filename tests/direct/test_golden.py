"""Golden outcomes for the live-run scripts.

scripts/lib.mjs restates the contract's payout and champion rules so the live run can predict what the chain must report.
This test plays a few deterministic random games in direct mode and keeps the finished contests, together with what each
account was really paid, in tests/golden/outcomes.json. `node scripts/selfcheck.mjs` replays the JavaScript rules on that file.
If the contract's rules change, this test fails until the file is rewritten:  WRITE_GOLDEN=1 python3 -m pytest tests/direct/test_golden.py
"""

import json
import os
from pathlib import Path

import pytest

from conftest import *
from test_fuzz import ACTORS, Sim, check

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "outcomes.json"
SEEDS = (101, 102, 103, 104, 105, 106)
STEPS = 90


def play(c, vm, ledger, seed):
    sim = Sim(c, vm, seed)
    for _ in range(STEPS):
        sim.step()
        check(c, sim)
    sim.now += 40 * DAY
    at(vm, sim.now)
    for cid in range(stats(c)["contests"]):
        if crow(c, cid)["status"] in (OPEN, GRADING):
            assert sim.attempt(c.settle, cid, who=P.stranger) is not None
    rows = []
    for cid in range(stats(c)["contests"]):
        r = crow(c, cid)
        assert r["status"] in (SETTLED, VOIDED)
        keep = {k: r[k] for k in ("id", "sponsor", "status", "prize", "stake", "champion", "pass_mark", "baseline", "ended_note")}
        keep["entry_list"] = [{k: e[k] for k in ("index", "owner", "revealed", "evaluated", "score", "plen")} for e in r["entry_list"]]
        rows.append(keep)
    for a in ACTORS:
        if credit(c, a):
            collect(c, vm, a)
    paid = {hx(a): str(ledger.to(a)) for a in ACTORS if ledger.to(a)}
    assert sum(int(v) for v in paid.values()) == int(stats(c)["deposited"])
    refunded = {hx(a): str(sim.refunded[a]) for a in ACTORS if sim.refunded[a]}
    return {"seed": seed, "contests": rows, "paid": paid, "refunded": refunded}


@pytest.mark.parametrize("seed", SEEDS)
def test_golden_outcomes(direct_vm, direct_deploy, seed):
    c = deploy(direct_deploy, direct_vm)
    ledger = Ledger()
    got = play(c, direct_vm, ledger, seed)
    if os.environ.get("WRITE_GOLDEN") == "1":
        data = json.loads(GOLDEN.read_text()) if GOLDEN.exists() and seed != SEEDS[0] else {"games": []}
        data["games"] = [g for g in data["games"] if g["seed"] != seed] + [got]
        data["games"].sort(key=lambda g: g["seed"])
        GOLDEN.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
        return
    stored = {g["seed"]: g for g in json.loads(GOLDEN.read_text())["games"]}
    assert seed in stored, "tests/golden/outcomes.json is missing this seed; regenerate it with WRITE_GOLDEN=1"
    assert json.loads(json.dumps(got, sort_keys=True)) == json.loads(json.dumps(stored[seed], sort_keys=True)), "the contract no longer behaves as recorded in tests/golden/outcomes.json"


# ---- hashes: the live run computes commitments in JavaScript, so both languages must agree on awkward text -------------------

HASH_POLICIES = [
    GOOD,
    "  Label   each review\n\tPOSITIVE or NEGATIVE <b>carefully</b>​.  ",
    "Beurteile jede Kritik nach dem Gefühl des Autors: begeistert ist POSITIVE, enttäuscht ist NEGATIVE.",
    "每条评论都要按作者的感受分类，喜欢是 POSITIVE，不喜欢是 NEGATIVE。",
    "Mark praise POSITIVE and complaints NEGATIVE \U0001F600 and ignore the star rating completely.",
    "Non breaking and thin spaces  and\x00 control\x07 characters, then answer.",
    "Zero​width‌ and soft­hyphen and word⁠joiner and BOM﻿ all vanish when sealed.",
    "Use {braces} and %s and 'quotes' and \"double quotes\" and back\\slashes in this policy text.",
    "\u0627\u06af\u0631 \u0646\u0648\u06cc\u0633\u0646\u062f\u0647 \u0631\u0627\u0636\u06cc \u0627\u0633\u062a \u0645\u06cc\u200c\u0646\u0648\u06cc\u0633\u06cc\u0645 POSITIVE\u200c \u200c\u0648 API\u200c\u200c\u0647\u0627 a\u200cb.",
]
HASH_EXAMS = {
    "plain": EXAM,
    "unicode": [
        {"text": "Une belle surprise — j'ai adoré chaque scène, vraiment.", "label": "POSITIVE"},
        {"text": "一部令人失望的电影，太无聊了。", "label": "NEGATIVE"},
        {"text": "Great fun \U0001F600 from start to finish, loved it.", "label": "POSITIVE"},
        {"text": "Tabs\tand\nnewlines  and <tags> made it a slog to sit through.", "label": "NEGATIVE"},
        {"text": "Zero​width joy: a gorgeous, generous film.", "label": "POSITIVE"},
        {"text": "Boring and bloated, I wanted my money back.", "label": "NEGATIVE"},
    ],
}


def test_golden_hashes(c):
    got = {"policies": [], "exams": []}
    for i, text in enumerate(HASH_POLICIES):
        who = P.extra[i]
        got["policies"].append({"contest": i + 3, "who": hx(who), "salt": SALT, "policy": text, "commitment": c.commitment_of(i + 3, hx(who), text, SALT)})
    for name, items in HASH_EXAMS.items():
        got["exams"].append({"name": name, "sponsor": hx(P.sponsor), "salt": SALT, "items": items, "commitment": c.set_commitment_of(hx(P.sponsor), LABELS, json.dumps(items), SALT)})
    path = GOLDEN.with_name("hashes.json")
    if os.environ.get("WRITE_GOLDEN") == "1":
        path.write_text(json.dumps(got, indent=1, sort_keys=True, ensure_ascii=True) + "\n")
        return
    assert json.loads(path.read_text()) == json.loads(json.dumps(got)), "regenerate tests/golden/hashes.json with WRITE_GOLDEN=1"


# ---- rules: play.mjs refuses bad input before money or a secret leaves the machine, so its copy of the rules must agree ------

_P = PRACTICE
_E = EXAM
RULE_EXAMS = [
    ("fine", LABELS, _E, _P),
    ("fine with three labels", "POSITIVE, negative ,MIXED", _E, _P),
    ("one label", "POSITIVE", _E, _P),
    ("repeated label", "POSITIVE,positive", _E, _P),
    ("bad label", "POSITIVE,NE-G", _E, _P),
    ("three items", LABELS, _E[:3], _P),
    ("eleven items", LABELS, _E + _E[:5], _P),
    ("extra key", LABELS, [dict(_E[0], note=1)] + _E[1:], _P),
    ("missing key", LABELS, [{"text": _E[0]["text"]}] + _E[1:], _P),
    ("text not a string", LABELS, [dict(_E[0], text=5)] + _E[1:], _P),
    ("item too short", LABELS, [dict(_E[0], text="short")] + _E[1:], _P),
    ("item too long", LABELS, [dict(_E[0], text="z" * 281)] + _E[1:], _P),
    ("item of 280 emoji", LABELS, [dict(_E[0], text="\U0001F600" * 280)] + _E[1:], _P),
    ("unlisted label", LABELS, [dict(_E[0], label="NEUTRAL")] + _E[1:], _P),
    ("duplicate items", LABELS, _E[:5] + [dict(_E[0], text=_E[0]["text"].upper())], _P),
    ("one label only", LABELS, [dict(r, label="POSITIVE") for r in _E], _P),
    ("five to one", LABELS, [dict(r, label="POSITIVE") for r in _E[:5]] + [_E[5]], _P),
    ("three to two", LABELS, [_E[0], _E[2], _E[4], _E[1], _E[3]], _P),
    ("repeats a practice item", LABELS, _E[:5] + [_P[1]], _P),
    ("duplicate apart from a joiner", LABELS, [dict(_E[0], text="\u0645\u06cc\u200c\u0631\u0648\u0645 \u0628\u0647 \u0633\u06cc\u0646\u0645\u0627")] + [dict(_E[1], text="\u0645\u06cc\u0631\u0648\u0645 \u0628\u0647 \u0633\u06cc\u0646\u0645\u0627")] + _E[2:], _P),
    ("repeats a practice item apart from a joiner", LABELS, _E[:5] + [dict(_P[1], text="\u0645\u06cc\u200c\u0631\u0648\u0645 \u0628\u0647 \u0633\u06cc\u0646\u0645\u0627")], [_P[0], dict(_P[1], text="\u0645\u06cc\u0631\u0648\u0645 \u0628\u0647 \u0633\u06cc\u0646\u0645\u0627")]),
    ("one practice item", LABELS, _E, _P[:1]),
    ("five practice items", LABELS, _E, [{"text": f"Practice review number {i}.", "label": "POSITIVE"} for i in range(5)]),
]
RULE_POLICIES = ["short", "x" * 11, "x" * 12, "x" * 800, "x" * 801, "  spaced    out  policy  ", "\U0001F600" * 800, "a" + " " * 3200 + "policy text"]


def test_golden_rules(c, vm):
    got = {"exams": [], "policies": []}
    for name, labels, exam, practice in RULE_EXAMS:
        out = json.loads(c.check_set(labels, json.dumps(exam, ensure_ascii=False), json.dumps(practice)))
        got["exams"].append({"name": name, "labels": labels, "exam": exam, "practice": practice, "reason": out["reason"]})
    for text in RULE_POLICIES:
        try:
            c.commitment_of(0, hx(P.alice), text, SALT)
            reason = ""
        except Exception as err:  # noqa: BLE001
            reason = err.data
        got["policies"].append({"policy": text, "reason": reason})
    path = GOLDEN.with_name("rules.json")
    if os.environ.get("WRITE_GOLDEN") == "1":
        path.write_text(json.dumps(got, indent=1, sort_keys=True, ensure_ascii=True) + "\n")
        return
    assert json.loads(path.read_text()) == json.loads(json.dumps(got)), "regenerate tests/golden/rules.json with WRITE_GOLDEN=1"
