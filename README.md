# Proctor

A blind exam for prompts, graded by the validators' own language model, on GenLayer Studionet.

A sponsor funds a prize and seals an exam: labelled test items hidden behind a hash. Contestants each write a prompt (a *policy*) and seal it behind their own hash. Once every policy is public, the sponsor opens the exam, and the network's LLM **executes each policy on the exam items**. The score decides who is paid. The winning policy then stays on chain as a classifier anyone can call.

Nothing in the contract judges quality by itself. The model is the examinee's engine, consensus is the invigilator, and the contract is the marking scheme.

## Why the AI is part of the contract, not decoration

- **The model does the work the money depends on.** Without `evaluate`, no policy has a score and nobody can win. The prize cannot move without a model run that every validator reproduces.
- **One item, one call.** The model is asked about each item separately, so a label can depend only on the policy and that item. Shown the whole exam at once, a policy could answer by position ("the first three are POSITIVE") without reading anything, and on a four-item exam two such entries would be sure to include one that passes.
- **Exact agreement, no tolerance.** In `evaluate`, the leader and every validator run the same prompts and must produce the *identical answer vector* (one label per exam item). A validator disagrees on any difference. The contract, not the model, turns answers into a score, so the number that moves value is derived from something all validators agreed on exactly.
- **The model's output is bound to the outcome.** Anything the model says that is not a known label, including a reply that cannot be read, is stored as `?` and scores nothing. A model call that fails, or validators that answer differently, change nothing: the entry stays ungraded, so a flaky prompt hurts only its owner.
- **The result keeps working afterwards.** `consult(contest, text)` runs the champion's policy on any text, again under exact consensus, and logs the label. `probe(contest, policy)` runs any policy on the public practice items, so a contestant can test a draft before sealing.

## How a contest runs

| Phase | Who | What |
|---|---|---|
| Open | sponsor | `open_contest` with the prize attached: title, brief, labels, 2 to 4 public practice items, the exam commitment, the stake, windows. The exam itself is not on chain. |
| Commit | contestants | `commit(id, hash)` with exactly the stake. The hash binds contest, sender, a salt and the policy. |
| Reveal | contestants | `reveal(id, policy, salt)`. Unrevealed entries forfeit their stake into the pool. |
| Exam | sponsor | `reveal_exam(id, items, salt)` after the reveal window, before the exam window ends. It must match the commitment from `open_contest`. The contract computes the baseline (score of always giving the most common label) and the pass mark. |
| Grading | anyone | `evaluate(id, entry)` once per revealed entry. The model runs the policy on each item in a call of its own; the calls are started together. |
| Settle | anyone | `settle(id)` when every revealed entry is graded or the grading window ran out. |
| Collect | payees | `collect()` withdraws what the contract owes the caller. |

The order is the point: policies are public before the exam is, so a sponsor cannot tailor the exam to a policy, and contestants cannot tailor a policy to the exam. A contestant who probes a draft shows the draft to everyone, which is the price of testing it early.

### Who wins

The champion is the revealed, graded entry with the highest score that reaches the **pass mark** `max(baseline + 1, ceil(3N/4))` for an exam of `N` items. Ties go to the shorter policy, then the earlier entry. A constant answer cannot reach the pass mark: the contract refuses an exam where one label covers more than half the items (rounded up, so 3 of 5 is allowed). A lucky guess can. With two labels, random answers pass about 31% of the time on 4 items, 11% on 6, 14% on 8 and 5% on 10. Use more items, or more labels.

### Where the money goes

- Every revealed entry always gets its **stake back**.
- Stakes of entries that never revealed are forfeited into the **pool**, together with the prize.
- The pool goes to the champion.
- If nobody reaches the pass mark, or the sponsor never opens the exam, the pool is split equally among the revealed entries (the remainder, a few wei, goes to the first revealed entry).
- If nobody revealed, the sponsor gets the prize and the forfeited stakes back.
- A sponsor can cancel a contest nobody has entered and gets the prize back.
- Payouts are credits first; `collect` sends them. The contract tracks `deposited = paid + owed + locked` and exposes `solvency()` so anyone can check the books.
- **A refused payment comes back as credit.** Studio moves the attached value into the contract before the method runs and does not return it when the method fails. So a refused `open_contest` or `commit` that carries value does not fail: the transaction succeeds, changes no contest, returns `-1`, credits the value to the sender (who takes it back with `collect`) and records the reason for `refusal_of(address)`. A client must therefore read the return value or `refusal_of`; a successful transaction alone does not mean the contest was opened or entered. A refused call without value fails with the reason, like every other method.

## Contract interface

Writes: `open_contest` (payable), `cancel`, `reveal_exam`, `commit` (payable), `reveal`, `evaluate`, `settle`, `collect`, `probe`, `consult`.

Views: `get_contest`, `list_contests`, `contests_of`, `entry_of`, `commitment_of`, `set_commitment_of`, `check_set`, `preview`, `credit_of`, `refusal_of`, `record_of`, `stats`, `solvency`.

`open_contest` returns the new contest id and `commit` the entry index; both return `-1` when a call with value is refused. `refusal_of(address)` is JSON `{"count", "reason"}`: how many refusals were refunded to that address, and why the latest one.

`check_set(labels, cases, practice)` dry-runs the exam rules, including that no exam item repeats a practice item (pass `""` to skip that part). `commitment_of`, `set_commitment_of` and `preview` let a client compute exactly what it will send (the hashes, and with `preview(contest, policy, item)` the prompt the model would see for one practice item) before spending anything. The JavaScript in `scripts/lib.mjs` computes the same hashes independently, and the tests compare the two.

Limits worth knowing: 2 to 6 labels, 4 to 10 exam items (8 to 280 characters each), policies of 12 to 800 characters, entry windows from 60 seconds to 14 days, a grading window of at least 5 minutes, at most 4 live contests per sponsor. Text is cleaned before it is hashed or shown to the model: invisible characters removed, `<` and `>` replaced by typographic brackets, whitespace collapsed. The one exception is the zero-width non-joiner (U+200C), which Persian spelling needs: it is kept where it follows a visible character and precedes a letter of the Arabic script. Two items that differ only by it still count as the same item.

## Threat model and known limits

Covered by design: front-running a commitment (the hash binds the sender), copying another policy (it stays hidden until reveal), prompt injection through the framing (items and policies cannot open or close the tags), a sponsor changing the exam (hash), a sponsor stalling (the contest lapses and the pool goes to the revealed entries), a contestant stalling (forfeit), a validator that disagrees about a score (exact equality, no tolerance), and a refused call changing a contest (the tests check this for every refusal; the only thing a refusal with value writes is the sender's refund and its reason).

Not covered, stated plainly:

- A sponsor who controls contestants can rig their own contest. Honest contestants still lose no stake.
- Stakes are refunded, so extra entries from one person cost only fees. Each one is another chance to win, and together they can fill the entry slots.
- Probing shows a policy to everyone before reveal.
- A policy that works by luck on one exam can win; the pass mark and balanced exams limit this, they do not remove it.
- A policy that makes the model answer differently on each run cannot be graded; it fails consensus and its owner stays ungraded.
- A policy cannot see the other items, so it cannot answer by position or rank. It can still answer by some surface feature of the text (its first letter, its length). That is a guess like any other, and several entries give several guesses.
- Grading costs one model call per item: 4 to 10 calls for each `evaluate`, made by the leader and by every validator. The calls are started together. On the 2026-12-27 Studionet run, the three successful 6-item `evaluate` calls took 34 s, 142 s, and 153 s; other exam sizes have not been measured. In the Studio sources the fee budget pays for storage and receipt bytes rather than model calls, and time is limited separately (600 s per node by default). A validator that gets no usable reply disagrees with a leader that graded; if it fails the same way as a leader that failed, they agree and the entry stays ungraded.
- Value can still be stranded where the contract never gets to run its own code: value attached to a method that is not payable, to an unknown method or with the wrong number of arguments (only a hand-made client does that), or a payable call that ends `UNDETERMINED` or times out after Studio has already moved the value. No contract code can return it.
- If a payout transfer fails after the credit was cleared, that credit is lost. `collect` is only sent to the caller's own address.
- A grading window near the minimum lets quick graders race; the sponsor chooses it.

## Repository layout

```
contracts/proctor.py        the intelligent contract (GenVM v0.4 syntax)
tests/direct/               direct-mode tests: behaviour, adversarial, consensus, settlement, fuzz, golden games
tests/bridge/               local stand-in for the network used by the rehearsal (not a test)
tests/mutate.py             mutation testing of the contract against the suite
scripts/e2e.mjs             the live end-to-end run
scripts/play.mjs            by-hand commands for a deployed contract
scripts/*.mjs               shared pieces: pacing, fees, receipts, hashing, accounts
scripts/schema.py           writes artifacts/proctor.abi.json and checks the public interface
scripts/setup.sh, run-all.sh
artifacts/proctor.abi.json  the generated interface
reports/proctor-e2e-*.{md,json}  committed live Studionet reports
```

## Run it in a GitHub Codespace

1. Create a Codespace on this repository (the dev container installs Python, Node and every dependency). Optional: add Codespaces secrets `SPONSOR_KEY`, `ALICE_KEY`, `BOB_KEY`, `CAROL_KEY`, `STRANGER_KEY`.
2. If you did not add secrets, run `npm run keys`. It creates five fresh keys in `.env` and funds them on Studionet. These accounts are for Studionet only; never put real funds on them, and never commit `.env`.
3. `bash scripts/run-all.sh`

`run-all.sh` runs, in order: the static check, the direct-mode suite, the offline script checks, a rehearsal of the live run against the contract in direct mode, the interface check, and then the live run on Studionet. It writes `reports/summary-*.md`, and the live run writes `reports/proctor-e2e-*.md` and `.json` after every step. The exit code is 1 if anything failed.

The live run takes about 40 minutes because the contest windows are real time. `SKIP_LIVE=1 bash scripts/run-all.sh` runs only the local checks; `SKIP_LOCAL=1` runs only the live part.

### The live run

`node scripts/e2e.mjs` deploys a fresh contract (or uses `PROCTOR_ADDRESS`) and plays four scenarios: `basics` (views, commitment arithmetic against the contract, refused `open_contest` calls, with the refunds collected), `cancel`, `life` (the whole contest with four contestants: a careful policy, a shorter careful policy, a constant-answer policy, and one that is sealed and never revealed; probes, grading by the model, settlement, consultation and payouts) and `lapse` (the sponsor never opens the exam). `--only life,lapse` picks some, `--dry-run` prints the plan and touches no network, and `--local` rehearses everything offline.

Every check holds whatever the model answers. The script predicts commitments, scores, the champion and each account's credit to the wei from the contract's public rules, and compares them with the chain. It also checks that every refused call is refused *for the stated reason* and changes no contest (a refused call with value is a successful transaction that must credit exactly that value back), that `collect` moves the exact credit out of the contract and raises the balance by at least the credit minus a small network fee (allowing earlier fee refunds arriving at finalization), and that at the end the contract holds exactly what its books say it owes, no less and no more. What the model is expected to say (the careful policy passes, the constant one does not) is only reported as a note.

Settings (environment or `.env`; see `.env.example`). A value set in the shell or as a Codespaces secret wins over `.env`:

| Variable | Default | Meaning |
|---|---|---|
| `WINDOW_SCALE` | 1 | multiplies every contest window; use 2 on a slow network |
| `COMMIT_SECS`, `REVEAL_SECS`, `SET_SECS`, `EVAL_SECS` | 600, 360, 300, 900 | windows of the main contest |
| `PRIZE_GEN`, `STAKE_GEN` | 0.05, 0.01 | money of the main contest |
| `MODEL_TRIES` | 3 | a model call that failed consensus is sent again (it changed nothing) |
| `PAYOUT_WAIT_SECONDS` | 900 | how long to wait for a payout to reach the balance |
| `MIN_RPC_GAP_SECONDS` | 1.5 | pause between requests; never go below 1.5 |
| `FEE_BUFFER_GEN` | 1 | native tokens each account keeps above what it stakes |
| `PROCTOR_ADDRESS`, `E2E_USE_LAST` | empty | reuse a deployment instead of deploying |

### Fees and the endpoint

Studio v0.123 and later needs `fees` on every deploy and write, and `messageAllocations` on calls that send value (`collect`). The scripts ask the endpoint (`sim_getFeeConfig`) which path applies: a result means the new fee path, a method-not-found error means the legacy path, and a network error is retried, never taken for legacy. Fees come from `estimateTransactionFees` and `estimateTransactionFeesForWrite`; nothing is hard-coded. Requests are serialized, at least 1.5 seconds apart, and retried with backoff on 429, 502, 503, 504 and timeouts. Each account sends one transaction at a time, in order.

### By hand

```
node scripts/play.mjs help
node scripts/play.mjs sample
node scripts/play.mjs deploy
node scripts/play.mjs open --exam sample-exam.json --practice sample-practice.json
node scripts/play.mjs seal 0 "Label each review POSITIVE or NEGATIVE ..." --as alice
```

`play.mjs` keeps your salts in `.play-secrets.json` (git-ignored). It saves a secret before it sends the commitment and never overwrites one. Before anything is sealed or paid it applies the contract's rules to your policy or exam; if the contract still refuses `open` or `seal`, it prints the reason and how to collect the refunded value. It also refuses to `reveal` or `open-exam` outside the window, because a refused transaction would still publish the text. `node scripts/play.mjs --local-script steps.txt` runs a sequence of commands offline.

## Tests

```
python3 -m pytest                      # about 300 direct-mode tests, including the fuzzer and golden games
FUZZ_SEEDS=200 python3 -m pytest tests/direct/test_fuzz.py
python3 tests/mutate.py                # 191 deliberate bugs; every one must make the suite fail
node scripts/selfcheck.mjs             # hashes, predictions and fee shapes against the golden files, no network
genvm-lint lint contracts/proctor.py
python3 scripts/schema.py
```

- The direct suite pins GenVM `v0.6.0-rc16` and scripts the model, so it checks the contract's logic, not the model's judgement.
- The fuzzer plays random contests with a guided simulator and checks the books, the conservation of money and the champion rule after every step. The golden games fix whole outcomes and hashes, so any change in behaviour shows up in a diff (`WRITE_GOLDEN=1` regenerates them on purpose).
- The mutation run found two gaps that were closed with tests; the mutants that cannot change behaviour are listed, with the reason, at the top of `tests/mutate.py`.
- The live script itself was checked the same way: 30 deliberate contract bugs (payouts, who may act and when, refunds) were fed to its rehearsal, and it caught 29. The other one, a champion that ignores the pass mark, shows only when no policy reaches the mark; `LOCAL_MODEL=sloppy node scripts/e2e.mjs --local` rehearses that case and catches it.

What the local checks cannot tell you: how the real network schedules and prices transactions, how the real model answers, and how long a payout takes. Only the live run answers those.

## Latest Studionet run

- **Date (UTC):** `2026-12-27` (`2026-12-27T08-16-48`)
- **Network:** GenLayer Studionet (`https://studio.genlayer.com/api`, chain id `61999`, fee path `v6`)
- **Deployed contract:** `0x77E79150C1A38779E3F82C513890F13e1505c0be`
- **Windows used:** `COMMIT_SECS=900`, `REVEAL_SECS=720`, `SET_SECS=480`, `EVAL_SECS=1200`, `LAPSE_COMMIT_SECS=300`, `LAPSE_REVEAL_SECS=300`, `LAPSE_SET_SECS=180`
- **Live E2E result:** **336 checks passed, 0 failed**
- **Local and offline checks (same day, `SKIP_LIVE=1`):** static lint passed (`3 checks`), direct-mode pytest `298 passed, 0 failed`, offline script checks `161 passed, 0 failed` (`39` recorded contests, `9` with a champion), direct-mode rehearsal `350 passed, 0 failed`, ABI interface check passed (`10` writes, `13` views)
- **On-chain totals:** `3` contests, `6` entries, `3` graded, `1` settled, `2` voided, `2` probes, `1` consult; `deposited 0.361000000000000001 GEN`, `paid 0.316000000000000001 GEN`, `owed 0.045 GEN` (books balanced, no value stuck outside the books)
- **Consensus notes:** two repeated `probe` calls returned identical vectors (`["POSITIVE","NEGATIVE"]`, `3/5` validators agreed); `life` scores were Alice `6/6`, Bob `6/6`, Carol `3/6` (pass mark `5`), with Bob winning on shorter policy; champion `consult` agreed `3/5` (`POSITIVE`)
- **Committed reports:** [`reports/proctor-e2e-2026-12-27T08-16-48.md`](reports/proctor-e2e-2026-12-27T08-16-48.md) and [`reports/proctor-e2e-2026-12-27T08-16-48.json`](reports/proctor-e2e-2026-12-27T08-16-48.json)

## Requirements

Python 3.12 or newer, Node 20 or newer, `genlayer-test==0.30.0`, `genvm-linter==0.11.0`, `pycryptodome>=3.20`, `cloudpickle>=3.0`, `genlayer-js >= 2.0.0`, GenLayer CLI >= 0.40.0 if you deploy by other means. Studionet is `https://studio.genlayer.com/api`, chain id 61999.
