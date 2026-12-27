"""Mutation check of the test suite.

Each mutation breaks one rule of the contract on purpose. The suite must then fail; a mutation that survives means a rule
that no test protects. Run:  python3 tests/mutate.py [name-substring ...]
The mutations are applied to a throw-away copy of the project, so the real contract is never touched.

The run is resumable: results are appended to a tab-separated file (MUT_RESULTS, default in the temp directory) and
mutations already in it are skipped. MUT_BUDGET (seconds) makes the script stop between two mutations once it is spent,
so a long check can be run in several short sessions. Delete the results file to start over."""

import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(tempfile.gettempdir(), "proctor-mutation")
RESULTS = os.environ.get("MUT_RESULTS", os.path.join(tempfile.gettempdir(), "proctor-mutation-results.tsv"))
BUDGET = float(os.environ.get("MUT_BUDGET", "0")) or None
CONTRACT = os.path.join(WORK, "contracts", "proctor.py")

M = []


def m(name, old, new):
    M.append((name, old, new))


# ---- constants and the pass mark
# Mutations that cannot change behaviour are left out on purpose (each was examined by hand):
#   - ungraded entries compete: an entry that was never graded scores 0, and a champion needs the pass mark (at least 2), so it can never win
#   - either accounting check alone: what is given out always sums to prize + stakes, so both compare `held` with the same number and each
#     one catches what the other would (a test breaks the books and expects the refusal, which needs at least one of them)
#   - consult before settlement: a champion is only ever recorded when the contest is settled, so champion != 0 already implies SETTLED
#   - policies shown before the reveal: an entry's policy is stored empty until it is revealed, so hiding it again in the view changes nothing
#   - validators accept the same score: with the length already checked, 'every position equal' is exactly list equality
#   - leader shape unchecked: a list of the wrong length can never equal the validator's own answer vector

m("min prize lowered", "MIN_PRIZE = 10**16", "MIN_PRIZE = 10**15")
m("max prize raised", "MAX_PRIZE = 10**27", "MAX_PRIZE = 10**28")
m("min stake lowered", "MIN_STAKE = 10**15", "MIN_STAKE = 10**14")
m("max stake raised", "MAX_STAKE = 10**26", "MAX_STAKE = 10**27")
m("eleven entries allowed", "MIN_ENTRIES, MAX_ENTRIES = 2, 10", "MIN_ENTRIES, MAX_ENTRIES = 2, 11")
m("one entry allowed", "MIN_ENTRIES, MAX_ENTRIES = 2, 10", "MIN_ENTRIES, MAX_ENTRIES = 1, 10")
m("eleven cases allowed", "MIN_CASES, MAX_CASES = 4, 10", "MIN_CASES, MAX_CASES = 4, 11")
m("three cases allowed", "MIN_CASES, MAX_CASES = 4, 10", "MIN_CASES, MAX_CASES = 3, 10")
m("five practice items allowed", "MIN_PRACTICE, MAX_PRACTICE = 2, 4", "MIN_PRACTICE, MAX_PRACTICE = 2, 5")
m("one practice item allowed", "MIN_PRACTICE, MAX_PRACTICE = 2, 4", "MIN_PRACTICE, MAX_PRACTICE = 1, 4")
m("seven labels allowed", "MIN_LABELS, MAX_LABELS = 2, 6", "MIN_LABELS, MAX_LABELS = 2, 7")
m("live limit raised", "MAX_LIVE_PER_SPONSOR = 4", "MAX_LIVE_PER_SPONSOR = 5")
m("log size changed", "RING = 6", "RING = 5")
m("preview length changed", "PREVIEW = 60", "PREVIEW = 50")
m("short grading window allowed", "MIN_EVAL = 300", "MIN_EVAL = 60")
m("pass mark rounds down", "(3 * count + 3) // 4", "(3 * count) // 4")
m("pass mark is two thirds", "(3 * count + 3) // 4", "(2 * count + 2) // 3")
m("pass mark is only the baseline", "return max(baseline + 1, (3 * count + 3) // 4)", "return baseline + 1")
m("unknown answer is a label", 'UNKNOWN = "?"', 'UNKNOWN = "POSITIVE"')

# ---- hashes
m("policy hash loses the contest", 'str(contest_id) + "|" + owner_hex.lower()', 'owner_hex.lower()')
m("policy hash loses the owner", 'owner_hex.lower() + "|" + salt + "|" + policy', 'salt + "|" + policy')
m("policy hash loses the salt", 'owner_hex.lower() + "|" + salt + "|" + policy', 'owner_hex.lower() + "|" + policy')
m("exam hash loses the sponsor", 'sponsor_hex.lower() + "|" + salt', 'salt')
m("exam hash loses the salt", '"|" + salt + "|" + _canon(items)', '"|" + _canon(items)')
m("exam hash ignores labels", "return json.dumps([[t, l] for t, l in items], separators", "return json.dumps([[t] for t, l in items], separators")

# ---- text hygiene
m("angle brackets kept", 's = s.replace("<", "\\u2039").replace(">", "\\u203a")', "s = s")
m("invisible characters kept", "s = str(text).translate(_INVISIBLE)", "s = str(text)")
m("control characters kept", 's = "".join(ch if ch.isprintable() or ch == _ZWNJ else " " for ch in s)', "s = s")
m("whitespace not collapsed", 'return " ".join(s.split())', "return s.strip()")
m("labels not upper-cased", "labels = [part.strip().upper() for part in text.split(\",\")]", "labels = [part.strip() for part in text.split(\",\")]")
m("repeated labels allowed", "if len(set(labels)) != len(labels):", "if False:")
m("label shape unchecked", "if not _LABEL.match(label):", "if False:")
m("label count unchecked", "if len(labels) < MIN_LABELS or len(labels) > MAX_LABELS:", "if False:")
m("items may repeat", "if key in seen:", "if False:")
m("items may carry extra keys", 'set(row.keys()) != {"text", "label"}', "False")
m("item labels unchecked", "if label not in labels:", "if False:")
m("item length unchecked", "if len(text) < MIN_ITEM or len(text) > MAX_ITEM:", "if False:")
m("item count unchecked", "if not isinstance(data, list) or len(data) < low or len(data) > high:", "if not isinstance(data, list):")
m("blob size unchecked", "if not isinstance(blob, str) or len(blob) > MAX_BLOB:", "if not isinstance(blob, str):")
m("policy length unchecked", "if len(policy) < MIN_POLICY or len(policy) > MAX_POLICY:", "if False:")
m("salt shape unchecked", "if not isinstance(salt, str) or not _SALT.match(salt):", "if not isinstance(salt, str):")

# ---- the exam's own rules
m("constant exam allowed", "if len(counts) < 2:", "if False:")
m("lopsided exam allowed", "if baseline > (len(items) + 1) // 2:", "if baseline > len(items):")
m("lopsided limit off by one", "if baseline > (len(items) + 1) // 2:", "if baseline >= (len(items) + 1) // 2:")
m("baseline is the smallest group", "baseline = max(counts.values())", "baseline = min(counts.values())")
m("practice items may be reused", "if _norm(text) in shown:", "if False:")
m("exam hash unchecked", "if _set_hash(c.sponsor.as_hex, salt, items) != str(c.set_commit):", "if False:")
m("anyone may open the exam", 'if gl.message.sender_address != c.sponsor:\n            _fail("Only the sponsor can open the exam.")', "pass")
m("exam opens before the reveal window ends", "if int(c.status) != OPEN or now < int(c.reveal_end) or now >= int(c.set_end):", "if int(c.status) != OPEN or now >= int(c.set_end):")
m("exam opens at the last second late", "if int(c.status) != OPEN or now < int(c.reveal_end) or now >= int(c.set_end):", "if int(c.status) != OPEN or now < int(c.reveal_end) or now > int(c.set_end):")
m("exam opens with nobody revealed", 'if int(c.n_revealed) == 0:\n            _fail("Nobody revealed a policy; let the contest lapse.")', "pass")
m("exam count ignored", "items = _examples(cases, labels, int(c.n_cases), int(c.n_cases))", "items = _examples(cases, labels, MIN_CASES, MAX_CASES)")
m("grading window starts at the reveal end", "c.eval_end = u64(now + int(c.eval_secs))", "c.eval_end = u64(int(c.reveal_end) + int(c.eval_secs))")
m("baseline not stored", "c.baseline = u32(baseline)", "pass")
m("pass mark not stored", "c.pass_mark = u32(_pass_mark(len(items), baseline))", "c.pass_mark = u32(0)")

# ---- opening and cancelling
m("windows start late", "reveal_end = commit_end + reveal_secs", "reveal_end = now + reveal_secs")
m("exam window starts early", "set_end = reveal_end + set_secs", "set_end = commit_end + set_secs")
m("live limit unchecked", "if int(self.live.get(sponsor.as_hex, 0)) >= MAX_LIVE_PER_SPONSOR:", "if False:")
m("live limit off by one", "if int(self.live.get(sponsor.as_hex, 0)) >= MAX_LIVE_PER_SPONSOR:", "if int(self.live.get(sponsor.as_hex, 0)) > MAX_LIVE_PER_SPONSOR:")
m("prize bounds unchecked", "if prize < MIN_PRIZE or prize > MAX_PRIZE:", "if False:")
m("grading window bounds unchecked", "if eval_secs < MIN_EVAL or eval_secs > MAX_WINDOW:", "if False:")
m("window bounds unchecked", "if secs < MIN_WINDOW or secs > MAX_WINDOW:", "if False:")
m("cases bounds unchecked", "if n_cases < MIN_CASES or n_cases > MAX_CASES:", "if False:")
m("stake bounds unchecked", "if stake < MIN_STAKE or stake > MAX_STAKE:", "if False:")
m("entry bounds unchecked", "if max_entries < MIN_ENTRIES or max_entries > MAX_ENTRIES:", "if False:")
m("commitment shape unchecked at open", "if not _HEX64.match(commit):", "if False:")
m("title length unchecked", "if len(title_clean) < MIN_TITLE or len(title_clean) > MAX_TITLE:", "if False:")
m("brief length unchecked", "if len(brief_clean) < MIN_BRIEF or len(brief_clean) > MAX_BRIEF:", "if False:")
m("anyone may cancel", 'if gl.message.sender_address != c.sponsor:\n            _fail("Only the sponsor can cancel.")', "pass")
m("cancel with entries", "if int(c.status) != OPEN or len(c.entries) > 0:", "if int(c.status) != OPEN:")
m("cancel after the end", "if int(c.status) != OPEN or len(c.entries) > 0:", "if len(c.entries) > 0:")
m("hosted not counted", "self._bump(self.hosted, key)", "pass")
m("sponsor list not kept", "self.mine.get_or_insert_default(key).append(u32(contest_id))", "pass")
m("prize not locked", "self.locked = u256(int(self.locked) + prize)", "pass")
m("prize not deposited", "self.deposited = u256(int(self.deposited) + prize)", "pass")

# ---- committing
m("sponsor may enter", "if sender == c.sponsor:", "if False:")
m("stake may be higher", "if int(gl.message.value) != int(c.stake):", "if int(gl.message.value) < int(c.stake):")
m("stake may be lower", "if int(gl.message.value) != int(c.stake):", "if int(gl.message.value) > int(c.stake):")
m("one address may enter twice", "if int(self.slots.get(key, 0)) != 0:", "if False:")
m("contest may overfill", "if len(c.entries) >= int(c.max_entries):", "if len(c.entries) > int(c.max_entries):")
m("commit window one second long", "if int(c.status) != OPEN or now >= int(c.commit_end):", "if int(c.status) != OPEN or now > int(c.commit_end):")
m("commit window ignored", "if int(c.status) != OPEN or now >= int(c.commit_end):", "if int(c.status) != OPEN:")
m("commitment shape unchecked", 'if not _HEX64.match(digest):\n            _fail("A commitment is 64 lower-case hex characters.")', "pass")
m("slot key loses the contest", 'key = f"{contest_id}:{sender.as_hex}"', 'key = f"{sender.as_hex}"')
m("stake not held", "c.held = u256(int(c.held) + stake)", "pass")
m("stake not locked", "self.locked = u256(int(self.locked) + stake)", "pass")
m("stake not deposited", "self.deposited = u256(int(self.deposited) + stake)", "pass")
m("entries not counted", "self._bump(self.entered, sender.as_hex)", "pass")

# ---- revealing
m("reveal before the commit window ends", "if int(c.status) != OPEN or now < int(c.commit_end) or now >= int(c.reveal_end):", "if int(c.status) != OPEN or now >= int(c.reveal_end):")
m("reveal at the last second late", "if int(c.status) != OPEN or now < int(c.commit_end) or now >= int(c.reveal_end):", "if int(c.status) != OPEN or now < int(c.commit_end) or now > int(c.reveal_end):")
m("reveal unchecked", "if _policy_hash(contest_id, sender.as_hex, salt, clean) != str(e.commitment):", "if False:")
m("double reveal", 'if bool(e.revealed):\n            _fail("You already revealed.")', "pass")
m("reveal needs no entry", 'if slot == 0:\n            _fail("You have no entry in this contest.")', "slot = max(slot, 1)")
m("reveal count not kept", "c.n_revealed = u32(int(c.n_revealed) + 1)", "pass")
m("policy length not kept", "e.plen = u32(len(clean))", "e.plen = u32(0)")

# ---- the model
# (Mutations that cannot change behaviour, such as dropping a length check that exact equality already implies, are left out.)
m("validators accept anything", "return _same_answers(leaders_res.calldata, mine, allowed, count)", "return True")
m("validators accept a near match", "return list(theirs) == list(mine)", "return sum(1 for a, b in zip(theirs, mine) if a == b) >= count - 1")
m("validators ignore the leader's failure", "if not isinstance(leaders_res, gl.vm.Return):\n            return False", "pass")
m("validators agree to any failure", "return isinstance(leaders_res, gl.vm.UserError) and leaders_res.data == err.data", "return True")
m("validators agree to no failure", "return isinstance(leaders_res, gl.vm.UserError) and leaders_res.data == err.data", "return False")
m("leader labels unchecked", "if not isinstance(answer, str) or (answer != UNKNOWN and answer not in labels):", "if False:")
m("labels case sensitive", 'label = raw.strip().strip("\\"\'.").upper() if isinstance(raw, str) else ""', 'label = raw.strip().strip("\\"\'.") if isinstance(raw, str) else ""')
m("label quotes kept", 'label = raw.strip().strip("\\"\'.").upper() if isinstance(raw, str) else ""', 'label = raw.strip().upper() if isinstance(raw, str) else ""')
m("unlisted labels accepted", "return label if label in labels else UNKNOWN", "return label")
m("several answers to one item accepted", "row = row[0] if len(row) == 1 else None", "row = row[0] if row else None")
m("wrapped answer not unwrapped", 'row = row["answers"]', "pass")
m("bare label not read", "row = reply  # no JSON at all", "pass  # no JSON at all")
m("only the first bracket is tried", 'if ch in "{["][:40]', 'if ch in "{["][:1]')
m("any object taken for the answer", 'if isinstance(value, dict) and ("label" in value or "answers" in value):', "if True:")
m("model failure is swallowed", '_fail("The model gave no usable reply.")', "replies = [\"\" for _ in prompts]")
m("every call asks about the first item", "prompts = [_item_prompt(policy, allowed, text) for text in items]", "prompts = [_item_prompt(policy, allowed, items[0]) for text in items]")
m("preview ignores the item asked for", "str(c.practice[item].text)", "str(c.practice[0].text)")
m("preview item unchecked", "if item < 0 or item >= len(c.practice):", "if False:")
m("score counts wrong answers", "return sum(1 for a, e in zip(answers, expected) if a == e)", "return sum(1 for a, e in zip(answers, expected) if a != e)")
m("score counts unknown", "return sum(1 for a, e in zip(answers, expected) if a == e)", "return sum(1 for a, e in zip(answers, expected) if a == e or a == UNKNOWN)")
m("scorer recorded as the sponsor", "e.scored_by = gl.message.sender_address", "e.scored_by = c.sponsor")
m("answers not stored", 'e.answers = ",".join(answers)', 'e.answers = ""')

# ---- grading
m("grading after the deadline", "if int(c.status) != GRADING or now >= int(c.eval_end):", "if int(c.status) != GRADING:")
m("grading at the deadline", "if int(c.status) != GRADING or now >= int(c.eval_end):", "if int(c.status) != GRADING or now > int(c.eval_end):")
m("unrevealed entries graded", 'if not bool(e.revealed):\n            _fail("That entry never revealed its policy.")', "pass")
m("entries graded twice", 'if bool(e.evaluated):\n            _fail("That entry is already graded.")', "pass")
m("evaluated not counted", "c.n_evaluated = u32(int(c.n_evaluated) + 1)", "pass")
m("grading refuses unknown entries", "if entry_index < 0 or entry_index >= len(c.entries):", "if entry_index >= len(c.entries):")

# ---- settlement and money
m("champion ignores the pass mark", "if best < 0 or int(c.entries[best].score) < int(c.pass_mark):", "if best < 0:")
m("pass mark is exclusive", "if best < 0 or int(c.entries[best].score) < int(c.pass_mark):", "if best < 0 or int(c.entries[best].score) <= int(c.pass_mark):")
m("lowest score wins", "key = (-int(e.score), int(e.plen), i)", "key = (int(e.score), int(e.plen), i)")
m("longer policy wins a tie", "key = (-int(e.score), int(e.plen), i)", "key = (-int(e.score), -int(e.plen), i)")
m("later entry wins a tie", "key = (-int(e.score), int(e.plen), i)", "key = (-int(e.score), int(e.plen), -i)")
m("settle ignores unfinished grading", "if int(c.n_evaluated) < int(c.n_revealed) and now < int(c.eval_end):", "if False:")
m("settle waits past the deadline", "if int(c.n_evaluated) < int(c.n_revealed) and now < int(c.eval_end):", "if int(c.n_evaluated) < int(c.n_revealed):")
m("settle too early", 'if now < int(c.reveal_end):\n                _fail("Too early to settle.")', "pass")
m("settle before the sponsor's time is up", 'if now < int(c.set_end):\n                _fail("The sponsor still has time to open the exam.")', "pass")
m("settle at the last second", 'if now < int(c.set_end):\n                _fail("The sponsor still has time to open the exam.")', 'if now <= int(c.set_end):\n                _fail("The sponsor still has time to open the exam.")')
m("lapse not counted", "self._bump(self.lapsed, c.sponsor.as_hex)", "pass")
m("wins not counted", "self._bump(self.won, e.owner.as_hex)", "pass")
m("champion index off by one", "c.champion = u32(champion + 1)", "c.champion = u32(champion)")
m("revealed stakes not refunded", "            self._credit(c.entries[i].owner, stake)\n            given += stake", "            given += stake")
m("forfeits lost", "pool = int(c.prize) + stake * (total - len(revealed))", "pool = int(c.prize)")
m("forfeits refunded", "revealed = [i for i in range(total) if bool(c.entries[i].revealed)]", "revealed = list(range(total))")
m("champion not paid", "            self._credit(c.entries[champion].owner, pool)\n            given += pool", "            given += pool")
m("dust to the last entry", "self._credit(c.entries[revealed[0]].owner, rest)", "self._credit(c.entries[revealed[-1]].owner, rest)")
m("dust lost", "            if rest > 0:\n                self._credit(c.entries[revealed[0]].owner, rest)\n                given += rest", "            if rest > 0:\n                given += rest")
m("unsolved pays the sponsor", "        elif revealed:\n            share = pool // len(revealed)", "        elif False:\n            share = pool // len(revealed)")
m("nobody revealed pays nobody", "            self._credit(c.sponsor, pool)\n            given += pool", "            given += pool")
m("locked not released", "self.locked = u256(int(self.locked) - held)", "pass")
m("held not cleared", "c.held = u256(0)", "pass")
m("live count not freed", "self.live[sponsor] = u32(max(0, int(self.live.get(sponsor, 0)) - 1))", "pass")
m("settled not counted", "self.n_settled = u32(int(self.n_settled) + 1)", "pass")
m("voided not counted", "self.n_voided = u32(int(self.n_voided) + 1)", "pass")
m("end time not kept", "c.ended_at = u64(now)", "pass")
m("collect does not clear the credit", "self.credits[key] = u256(0)\n        self.owed", "self.owed")
m("collect does not lower the debt", "self.owed = u256(int(self.owed) - amount)", "pass")
m("collect does not count the payment", "self.paid = u256(int(self.paid) + amount)", "pass")
m("collect pays nothing", "_Recipient(who).emit_transfer(value=u256(amount))", "pass")
m("collect pays double", "_Recipient(who).emit_transfer(value=u256(amount))", "_Recipient(who).emit_transfer(value=u256(amount * 2))")
m("empty collect allowed", 'if amount <= 0:\n            _fail("Nothing to collect.")', "pass")
m("credit not owed", "self.owed = u256(int(self.owed) + amount)", "pass")

# ---- probing and consulting
m("probe on a void", 'if int(c.status) == VOIDED:\n            _fail("This contest was voided.")', "pass")
m("probe uses the exam", "items = [str(x.text) for x in c.practice]\n        expected = [str(x.label) for x in c.practice]\n        answers = _exam(clean", "items = [str(x.text) for x in c.cases]\n        expected = [str(x.label) for x in c.cases]\n        answers = _exam(clean")
m("probe log overwrites the first slot", "ring[total % RING] = trial", "ring[0] = trial")
m("probe log order lost", "start = total % RING if total > RING else 0", "start = 0")
m("probes not counted", "c.n_probes = u32(int(c.n_probes) + 1)", "pass")
m("consults not counted", "c.n_consults = u32(int(c.n_consults) + 1)", "pass")
m("consult without a champion", "if int(c.status) != SETTLED or int(c.champion) == 0:", "if int(c.status) != SETTLED:")
m("consult asks the first entry", "champion = c.entries[int(c.champion) - 1]", "champion = c.entries[0]")
m("consult text unchecked", "if len(asked) < MIN_ASK or len(asked) > MAX_ITEM:", "if False:")
m("consult answer lost", "return answers[0]", 'return ""')

# ---- views
m("listing cap lifted", "while index >= 0 and len(out) < min(limit, 50):", "while index >= 0 and len(out) < limit:")
m("listing oldest first", "index = total - 1 - offset", "index = offset")
m("solvency ignores the debt", "int(self.deposited) == int(self.paid) + int(self.owed) + int(self.locked)", "True")
m("solvency ignores the held money", "held == int(self.locked)\n", "True\n")

# ---- guards against an exam that cannot be opened, and the frame around the policy
m("check_set ignores the practice list", 'if practice != "":', "if False:")
m("check_set wraps its reason", '"reason": str(err.data)', '"reason": str(err)')
m("commitment handed out for a lopsided exam", "items = _examples(cases, _label_list(labels), MIN_CASES, MAX_CASES)\n        _check_balance(items)\n", "items = _examples(cases, _label_list(labels), MIN_CASES, MAX_CASES)\n")
m("opened exam may repeat practice", "_check_fresh(items, [str(x.text) for x in c.practice])", "pass")
m("blob limit too small for escaped text", "MAX_BLOB = 36000", "MAX_BLOB = 8000")

# ---- refused payable calls: the money must come back
m("a refusal with value raises", "        if value == 0:\n            raise err\n", "        if True:\n            raise err\n")
m("a refusal without value is swallowed", "        if value == 0:\n            raise err\n", "        if False:\n            raise err\n")
m("refund not credited", "        self._credit(who, value)\n", "")
m("refund not deposited", "self.deposited = u256(int(self.deposited) + value)", "pass")
m("refusal not counted", "self._bump(self.refusals, who.as_hex)", "pass")
m("refusal reason not kept", "self.refusal_notes[who.as_hex] = reason", "pass")
m("a refused call reports success", "self.deposited = u256(int(self.deposited) + value)\n        return -1\n", "self.deposited = u256(int(self.deposited) + value)\n        return 0\n")
m(
    "open refunds only its own refusals",
    "        except Exception as err:\n            return self._refuse(err)\n\n        key = sponsor.as_hex",
    "        except gl.vm.UserError as err:\n            return self._refuse(err)\n\n        key = sponsor.as_hex",
)
m(
    "commit refunds only its own refusals",
    "c, key, digest = self._check_commit(contest_id, sender, now, commitment)\n        except Exception as err:",
    "c, key, digest = self._check_commit(contest_id, sender, now, commitment)\n        except gl.vm.UserError as err:",
)
m("entry lookup trusts the caller's casing", 'f"{contest_id}:{_addr(who).as_hex}"', 'f"{contest_id}:{who}"')

# ---- the zero-width non-joiner, and replies that answer twice
m("joiners all dropped", 's = _ZWNJ_STRAY.sub("", _ZWNJ_RUN.sub(_ZWNJ, s))', 's = s.replace(_ZWNJ, "")')
m("stray joiners kept", 's = _ZWNJ_STRAY.sub("", _ZWNJ_RUN.sub(_ZWNJ, s))', "s = _ZWNJ_RUN.sub(_ZWNJ, s)")
m("joiner runs not collapsed", 's = _ZWNJ_STRAY.sub("", _ZWNJ_RUN.sub(_ZWNJ, s))', 's = _ZWNJ_STRAY.sub("", s)')
m("a joiner makes items different", 'return _clean(text).replace(_ZWNJ, "").lower()', "return _clean(text).lower()")
m("two places for one answer accepted", "            return UNKNOWN  # two places for one answer", "            pass  # two places for one answer")


def run(timeout=600):
    env = dict(os.environ)
    env.setdefault("GENVM_VERSION", "v0.6.0-rc16")
    p = subprocess.run(
        [sys.executable, "-m", "pytest", "-x", "-q", "--ff", "--ignore=tests/direct/test_fuzz.py", "tests/direct"],
        capture_output=True, text=True, timeout=timeout, cwd=WORK, env=env,
    )
    return p.returncode


def done():
    if not os.path.exists(RESULTS):
        return {}
    out = {}
    for line in open(RESULTS):
        name, _, verdict = line.rstrip("\n").partition("\t")
        if name:
            out[name] = verdict
    return out


def main(argv):
    started = time.time()
    if not os.path.isdir(WORK):
        shutil.copytree(ROOT, WORK, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", "artifacts", "reports", ".pytest_cache"))
    original = os.path.join(WORK, "contracts", "proctor.py")
    with open(os.path.join(ROOT, "contracts", "proctor.py")) as f:
        src = f.read()
    with open(original, "w") as f:
        f.write(src)
    # keep the copied tests in step with the real ones
    shutil.rmtree(os.path.join(WORK, "tests", "direct"), ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "tests", "direct"), os.path.join(WORK, "tests", "direct"), ignore=shutil.ignore_patterns("__pycache__"))
    wanted = [a.lower() for a in argv]
    known = done()
    for name, old, new in M:
        if wanted and not any(w in name.lower() for w in wanted):
            continue
        if name in known:
            continue
        if BUDGET and time.time() - started > BUDGET:
            print("budget spent, run again to continue", flush=True)
            break
        if src.count(old) != 1:
            verdict = f"SKIPPED (pattern found {src.count(old)} times)"
        else:
            with open(CONTRACT, "w") as f:
                f.write(src.replace(old, new, 1))
            t = time.time()
            try:
                code = run()
            except subprocess.TimeoutExpired:
                code = 1
            verdict = "killed" if code else "SURVIVED"
            print(f"{verdict:9} {name}  ({time.time() - t:.0f}s)", flush=True)
            with open(CONTRACT, "w") as f:
                f.write(src)
        if verdict.startswith("SKIPPED"):
            print(f"{verdict}  {name}", flush=True)
        with open(RESULTS, "a") as f:
            f.write(f"{name}\t{verdict}\n")
    known = done()
    bad = {n: v for n, v in known.items() if v != "killed"}
    todo = [n for n, _o, _n in M if n not in known and (not wanted or any(w in n.lower() for w in wanted))]
    print(f"\n{sum(1 for v in known.values() if v == 'killed')} killed, {len(bad)} not killed, {len(todo)} still to run")
    for n, v in bad.items():
        print("  ", v, "-", n)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
