"""Shared helpers for the direct-mode suite (genlayer-test fixtures).

The "model" in these tests is a table: for every policy text a test registers, the mocked LLM answers with the
labels the test wants for that policy. The contract itself still builds the real exam prompt, parses the reply and
scores it, so everything except the model's judgement is the production code path.
"""

import json
import os
import re
import sys
from datetime import datetime, timezone

import pytest

# The direct runner downloads a GenVM release to get the SDK. Pin the release the contract targets.
# Override with GENVM_VERSION=<tag> if you want to try another one.
GENVM_VERSION = os.environ.get("GENVM_VERSION", "v0.6.0-rc16")

CONTRACT = "contracts/proctor.py"
MODULE = "_contract_proctor"
GEN = 10**18
PRIZE = GEN  # 1 GEN
STAKE = GEN // 10  # 0.1 GEN

# contest states (the numbers the contract reports are names; these are for readability)
OPEN, GRADING, SETTLED, VOIDED = "OPEN", "GRADING", "SETTLED", "VOIDED"

T0 = int(datetime(2026, 12, 14, 12, 0, 0, tzinfo=timezone.utc).timestamp())
HOUR = 3600
DAY = 86400

# default windows used by open_contest(): every window lasts one hour
COMMIT_END = HOUR
REVEAL_END = 2 * HOUR
SET_END = 3 * HOUR

TITLE = "Sentiment sorting"
BRIEF = "Label short movie reviews as POSITIVE or NEGATIVE the way a careful human reader would."
LABELS = "POSITIVE,NEGATIVE"
PRACTICE = [
    {"text": "I loved every minute of this wonderful film.", "label": "POSITIVE"},
    {"text": "A dull, tedious mess that wasted my evening.", "label": "NEGATIVE"},
]
EXAM = [
    {"text": "An absolute delight from the first scene to the last.", "label": "POSITIVE"},
    {"text": "The plot collapses and the acting is painfully wooden.", "label": "NEGATIVE"},
    {"text": "Warm, funny and beautifully shot; I want to see it again.", "label": "POSITIVE"},
    {"text": "I walked out halfway through, bored and annoyed.", "label": "NEGATIVE"},
    {"text": "A moving story with a superb cast and a perfect ending.", "label": "POSITIVE"},
    {"text": "Lazy writing, flat jokes, and a finale that makes no sense.", "label": "NEGATIVE"},
]
EXPECTED = [row["label"] for row in EXAM]
N = len(EXAM)
BASELINE = 3  # three of each label

GOOD = "Label each review POSITIVE when the writer enjoyed the film and NEGATIVE when they did not."
BEST = "Say POSITIVE for praise, NEGATIVE for complaints; judge the writer's feeling."  # shorter than GOOD
OKAY = "Choose the label that matches how the reviewer felt about the film overall, if unsure say POSITIVE."
BAD = "Always answer POSITIVE no matter what the review says, every single time."
FLIP = "Answer the opposite of the review's real feeling for every item, every single time."

SALT = "salt-0123456789"
SALT_2 = "other-salt-4567"


# ---- clocks, callers, value ------------------------------------------------------------------------------------------


def hx(a) -> str:
    """Lower-case 0x form of an address object, raw bytes or a hex string."""
    if isinstance(a, str):
        return a.lower()
    if hasattr(a, "as_hex"):
        return str(a.as_hex).lower()
    return "0x" + bytes(a).hex()


def at(vm, offset: int) -> None:
    """Move the chain clock to T0 + offset seconds."""
    vm.warp(datetime.fromtimestamp(T0 + offset, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))


def act(vm, who, value: int = 0):
    """The next call is made by `who` and carries `value`."""
    try:
        vm.deal(who, 1000 * GEN)
    except Exception:
        pass
    vm.sender = who
    vm.value = value


class Wire:
    """Stands in for the chain-level transfer so that payouts can be inspected."""

    sent = []

    def __init__(self, who):
        self.who = who

    def emit_transfer(self, **kw):
        Wire.sent.append((hx(self.who), int(kw["value"])))


class Ledger:
    def __init__(self):
        Wire.sent = []

    @property
    def sent(self):
        return Wire.sent

    def to(self, who) -> int:
        key = hx(who)
        return sum(v for a, v in Wire.sent if a == key)

    def total(self) -> int:
        return sum(v for _, v in Wire.sent)

    def count(self) -> int:
        return len(Wire.sent)


@pytest.fixture
def ledger():
    return Ledger()


def _forget_contract_class() -> None:
    """The SDK keeps one contract class per process; drop it so every test can deploy afresh."""
    for name in ("genlayer.gl.genvm_contracts", "genlayer.genvm_contracts"):
        registry = sys.modules.get(name)
        if registry is not None and hasattr(registry, "__known_contract__"):
            registry.__known_contract__ = None


def deploy(direct_deploy, direct_vm):
    at(direct_vm, 0)
    direct_vm.check_pickling = True  # the closures handed to the VM must be serializable
    _forget_contract_class()
    c = direct_deploy(CONTRACT, sdk_version=GENVM_VERSION)
    mod = sys.modules[MODULE]
    mod._Recipient = Wire
    Wire.sent = []
    return c


def mod():
    """The loaded contract module (for its pure helpers)."""
    return sys.modules[MODULE]


def _actor(n: int) -> bytes:
    return bytes([0xC0, n]) + bytes(18)


class P:
    """Fixed actors, as raw 20-byte addresses."""

    sponsor = _actor(1)
    sponsor2 = _actor(2)
    alice = _actor(3)
    bob = _actor(4)
    carol = _actor(5)
    dave = _actor(6)
    stranger = _actor(7)
    extra = [_actor(20 + i) for i in range(30)]


ZERO_ADDRESS = "0x" + "0" * 40


# ---- independent keccak (not the SDK's) ------------------------------------------------------------------------------


def keccak_hex(text: str) -> str:
    try:
        from Crypto.Hash import keccak

        h = keccak.new(digest_bits=256)
        h.update(text.encode("utf-8"))
        return h.hexdigest()
    except ImportError:  # pragma: no cover
        from eth_hash.auto import keccak as k

        return k(text.encode("utf-8")).hex()


def _arabic_letter(ch: str) -> bool:
    spans = ((0x620, 0x65F), (0x66E, 0x6D3), (0x6D5, 0x6D5), (0x6E5, 0x6E6), (0x6EE, 0x6FC), (0x750, 0x77F), (0x8A0, 0x8C7))
    return any(low <= ord(ch) <= high for low, high in spans)


def clean(text: str) -> str:
    """The contract's text hygiene, restated: no zero-width characters, angle brackets become quotation marks.
    A zero-width non-joiner stays only after a visible character and before a letter of the Arabic script."""
    for ch in "\u200b\u200d\u2060\ufeff\u00ad":
        text = text.replace(ch, "")
    text = text.replace("<", "\u2039").replace(">", "\u203a")
    text = "".join(ch if ch.isprintable() or ch == "\u200c" else " " for ch in text)
    while "\u200c\u200c" in text:
        text = text.replace("\u200c\u200c", "\u200c")
    kept = []
    for i, ch in enumerate(text):
        after_visible = i > 0 and text[i - 1] != " "
        before_letter = i + 1 < len(text) and _arabic_letter(text[i + 1])
        if ch != "\u200c" or (after_visible and before_letter):
            kept.append(ch)
    return " ".join("".join(kept).split())


def policy_commitment(cid: int, who, salt: str, policy: str) -> str:
    return keccak_hex(f"proctor|policy|{cid}|{hx(who)}|{salt}|{clean(policy)}")


def canon(items) -> str:
    return json.dumps([[r["text"], r["label"]] for r in items], separators=(",", ":"), ensure_ascii=True)


def exam_commitment(sponsor, salt: str, items=EXAM) -> str:
    return keccak_hex(f"proctor|exam|{hx(sponsor)}|{salt}|{canon(items)}")


# ---- reading the contract --------------------------------------------------------------------------------------------


def stats(c) -> dict:
    return json.loads(c.stats())


def books(c) -> dict:
    return json.loads(c.solvency())


def _lowered(row):
    """The contract reports checksummed addresses; the tests compare lower-case ones."""
    if isinstance(row, dict):
        for k, v in list(row.items()):
            if k in ("sponsor", "owner", "scored_by", "by") and isinstance(v, str):
                row[k] = v.lower()
            elif isinstance(v, list):
                for x in v:
                    _lowered(x)
    return row


def crow(c, cid: int) -> dict:
    return _lowered(json.loads(c.get_contest(cid)))


def entry(c, cid: int, who):
    row = json.loads(c.entry_of(cid, hx(who)))
    return _lowered(row) if row is not None else None


def credit(c, who) -> int:
    return int(c.credit_of(hx(who)))


def record(c, who) -> dict:
    return json.loads(c.record_of(hx(who)))


# ---- the model, as a table -------------------------------------------------------------------------------------------


def fence(label, shape="object") -> str:
    """A model reply for one item: JSON inside a code fence (the mock layer would turn bare JSON into a dict)."""
    if shape == "object":
        body = {"label": label}
    elif shape == "list":
        body = [{"label": label}]
    elif shape == "wrapped":
        body = {"answers": [{"n": 1, "label": label}]}
    elif shape == "bare":
        body = [label]
    else:
        raise ValueError(shape)
    return "Here is my answer.\n```json\n" + json.dumps(body) + "\n```\nDone."


def prompt_of(policy: str, text: str = "") -> str:
    """A pattern for the prompt of one policy, and of one item when `text` is given."""
    pattern = r"<policy>" + re.escape(policy) + r"</policy>"
    return pattern + r"\n<item>" + re.escape(clean(text)) + r"</item>" if text else pattern


def teach(vm, table, shape="object", items=None):
    """Register, for each policy text, the labels the mocked model returns for it.

    A list of one label answers any item (a consultation). A longer list is matched to the items by their text: the
    exam or the practice list, told apart by length, unless `items` names another one."""
    vm.clear_mocks()
    for policy, answers in table.items():
        if len(answers) == 1:
            vm.mock_llm(prompt_of(policy), fence(answers[0], shape))
            continue
        rows = items or {len(EXAM): EXAM, len(PRACTICE): PRACTICE}[len(answers)]
        assert len(rows) == len(answers)
        for row, label in zip(rows, answers):
            vm.mock_llm(prompt_of(policy, row["text"]), fence(label, shape))


def right(n=N, labels=EXPECTED):
    return list(labels[:n])


def wrong_at(*positions, labels=EXPECTED):
    """The expected labels with the answers at `positions` (0-based) flipped."""
    flip = {"POSITIVE": "NEGATIVE", "NEGATIVE": "POSITIVE"}
    return [flip[x] if i in positions else x for i, x in enumerate(labels)]


def all_(label, n=N):
    return [label] * n


def standard_model(vm):
    """GOOD gets 6/6, BEST 6/6, OKAY 5/6 (the pass mark), BAD scores the baseline, FLIP 0/6."""
    teach(
        vm,
        {
            GOOD: right(),
            BEST: right(),
            OKAY: wrong_at(0),
            BAD: all_("POSITIVE"),
            FLIP: wrong_at(*range(N)),
        },
    )


# ---- actions ---------------------------------------------------------------------------------------------------------


def open_contest(
    c,
    vm,
    sponsor=P.sponsor,
    prize=PRIZE,
    title=TITLE,
    brief=BRIEF,
    labels=LABELS,
    practice=None,
    exam=None,
    exam_salt=SALT,
    n_cases=None,
    stake=STAKE,
    max_entries=5,
    commit_secs=HOUR,
    reveal_secs=HOUR,
    set_secs=HOUR,
    eval_secs=HOUR,
    set_commit=None,
    start=None,
):
    if start is not None:
        at(vm, start)
    practice = PRACTICE if practice is None else practice
    exam = EXAM if exam is None else exam
    n_cases = len(exam) if n_cases is None else n_cases
    set_commit = exam_commitment(sponsor, exam_salt, exam) if set_commit is None else set_commit
    act(vm, sponsor, prize)
    cid = c.open_contest(
        title, brief, labels, json.dumps(practice), set_commit, n_cases, stake, max_entries,
        commit_secs, reveal_secs, set_secs, eval_secs,
    )
    vm.value = 0
    return cid


def join(c, vm, cid, who, policy=GOOD, salt=SALT, stake=None, commitment=None):
    """Commit a policy. Returns the entry index."""
    stake = int(crow(c, cid)["stake"]) if stake is None else stake
    commitment = policy_commitment(cid, who, salt, policy) if commitment is None else commitment
    act(vm, who, stake)
    index = c.commit(cid, commitment)
    vm.value = 0
    return index


def show(c, vm, cid, who, policy=GOOD, salt=SALT):
    act(vm, who)
    return c.reveal(cid, policy, salt)


def open_exam(c, vm, cid, sponsor=P.sponsor, exam=None, salt=SALT):
    act(vm, sponsor)
    return c.reveal_exam(cid, json.dumps(EXAM if exam is None else exam), salt)


def grade(c, vm, cid, entry_index, who=P.stranger):
    act(vm, who)
    return c.evaluate(cid, entry_index)


def settle(c, vm, cid, who=P.stranger):
    act(vm, who)
    return c.settle(cid)


def collect(c, vm, who):
    act(vm, who)
    return c.collect()


def scene(c, vm, players=None, **kw):
    """A contest in its reveal window with the given players committed (not yet revealed).

    players: list of (address, policy, salt); default alice with GOOD and bob with OKAY.
    Returns (contest id, players).
    """
    players = players if players is not None else [(P.alice, GOOD, SALT), (P.bob, OKAY, SALT)]
    kw.setdefault("start", 0)
    cid = open_contest(c, vm, **kw)
    at(vm, 10)
    for who, policy, salt in players:
        join(c, vm, cid, who, policy, salt)
    at(vm, COMMIT_END + 10)
    return cid, players


def revealed(c, vm, players=None, **kw):
    """Contest in the exam window; everybody revealed."""
    cid, players = scene(c, vm, players, **kw)
    for who, policy, salt in players:
        show(c, vm, cid, who, policy, salt)
    at(vm, REVEAL_END + 10)
    return cid, players


def grading(c, vm, players=None, **kw):
    """Contest in the grading phase; the model table is the standard one."""
    cid, players = revealed(c, vm, players, **kw)
    open_exam(c, vm, cid, sponsor=kw.get("sponsor", P.sponsor), exam=kw.get("exam"), salt=kw.get("exam_salt", SALT))
    standard_model(vm)
    return cid, players


def graded(c, vm, players=None, **kw):
    """Every revealed entry has been graded."""
    cid, players = grading(c, vm, players, **kw)
    for i in range(len(players)):
        grade(c, vm, cid, i)
    return cid, players


def fingerprint(c) -> str:
    """Everything observable about the contract, so that a refused call can be shown to change nothing."""
    s = stats(c)
    return json.dumps(
        [s, books(c), [crow(c, i) for i in range(s["contests"])], list(Wire.sent)],
        sort_keys=True,
    )


PAYABLE = ("open_contest", "commit")


def refusal(c, who) -> dict:
    return json.loads(c.refusal_of(hx(who)))


def before_refund(c, who) -> tuple:
    """What assert_refunded needs to know from before the call."""
    return fingerprint(c), credit(c, who), refusal(c, who)["count"]


def assert_refunded(c, who, value: int, before: tuple) -> None:
    """A refused call that carried value: the value is now owed to the sender, and nothing else has changed."""
    state, owed_to_who, count = before
    s, b, rows, sent = json.loads(fingerprint(c))
    for book in (s, b):
        for key in ("deposited", "owed"):
            book[key] = str(int(book[key]) - value)
    assert json.dumps([s, b, rows, sent], sort_keys=True) == state, "a refused call changed more than the refund"
    assert credit(c, who) == owed_to_who + value, "the value was not credited back to the sender"
    assert refusal(c, who)["count"] == count + 1, "the refusal was not counted"


def refuse(c, vm, msg, fn, *args, who=None, value=0):
    """The call must be refused with `msg`. Without value it raises and leaves the contract exactly as it was.
    A payable call with value does not raise: it returns -1 and turns the value into the sender's credit."""
    if who is not None:
        act(vm, who, value)
    carried, sender = int(vm.value), vm.sender
    if carried and fn.__name__ in PAYABLE:
        before = before_refund(c, sender)
        out = fn(*args)
        vm.value = 0
        assert out == -1, f"{fn.__name__} should have been refused, it returned {out!r}"
        assert_refunded(c, sender, carried, before)
        reason = refusal(c, sender)["reason"]
        assert msg is None or msg in reason, f"refused for another reason: {reason}"
        return
    before = fingerprint(c)
    with vm.expect_revert(msg):
        fn(*args)
    vm.value = 0
    assert fingerprint(c) == before, "a refused call changed the contract"


# ---- fixtures shared by the test files -------------------------------------------------------------------------------


@pytest.fixture
def c(direct_vm, direct_deploy):
    return deploy(direct_deploy, direct_vm)


@pytest.fixture
def vm(direct_vm):
    return direct_vm
