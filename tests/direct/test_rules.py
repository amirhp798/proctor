"""Guards that keep a sponsor from sealing an exam that could never be opened, and the shape of what the model is told."""

import json

from conftest import *


def verdict(c, exam, practice=PRACTICE, labels=LABELS):
    return json.loads(c.check_set(labels, json.dumps(exam), "" if practice is None else json.dumps(practice)))


def test_check_set_reports_the_contracts_own_words(c, vm):
    out = verdict(c, [dict(r, label="POSITIVE") for r in EXAM])
    assert out["reason"] == "The exam must use at least two different labels."


def test_check_set_catches_an_exam_that_repeats_a_practice_item(c, vm):
    leak = EXAM[:5] + [{"text": "  a DULL,   tedious mess that wasted my evening. ", "label": "NEGATIVE"}]
    assert verdict(c, leak)["reason"] == "An exam item repeats a practice item."
    assert verdict(c, leak, practice=None)["ok"] is True  # "" skips the comparison
    assert verdict(c, EXAM)["ok"] is True
    assert "between 2 and 4" in verdict(c, EXAM, practice=PRACTICE[:1])["reason"]


def test_a_commitment_is_not_handed_out_for_an_exam_that_cannot_be_opened(c, vm):
    lopsided = [dict(r, label="POSITIVE") for r in EXAM[:5]] + [EXAM[5]]
    with vm.expect_revert("rounded up"):
        c.set_commitment_of(hx(P.sponsor), LABELS, json.dumps(lopsided), SALT)


def test_the_largest_legal_exam_fits_even_when_fully_escaped(c, vm):
    """Ten items of 280 characters outside the basic plane: twelve characters of JSON per code point."""
    items = [{"text": f"{i} " + "\U0001F600" * 278, "label": "POSITIVE" if i < 5 else "NEGATIVE"} for i in range(10)]
    blob = json.dumps(items)  # ensure_ascii, the default of json.dumps
    assert len(blob) > 30_000
    assert json.loads(c.check_set(LABELS, blob, ""))["ok"] is True
    assert c.set_commitment_of(hx(P.sponsor), LABELS, blob, SALT) == exam_commitment(P.sponsor, SALT, items)
