// Offline check of the rules the live run relies on. It needs no network and no keys:
//   node scripts/selfcheck.mjs
// 1. commitments computed here (JavaScript) must equal the ones the contract's own views produced in direct mode
//    (tests/golden/hashes.json), including awkward text: markup, zero-width characters, accents, CJK, emoji, control characters;
// 2. the champion and the exact payout predicted from a finished contest must equal what the contract really paid in the
//    random games recorded in tests/golden/outcomes.json;
// 3. the fee helpers pick the right path and shape for each kind of call;
// 4. the input rules play.mjs applies before sending give the contract's own verdicts (tests/golden/rules.json);
// 5. a transaction without consensus is never a success, and nothing that may already have been sent is sent again.
import { readFileSync } from "node:fs";
import { clean, policyCommitment, examCommitment, championOf, expectedCredits, passMark, baselineOf, scoreOf, fmt, examProblem, policyProblem } from "./lib.mjs";
import { submitOnce } from "./driver.mjs";
import { feesArg } from "./fees.mjs";
import { outcome } from "./receipt.mjs";

let failed = 0;
let passed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) passed++;
  else {
    failed++;
    console.log(`FAIL ${name} ${detail}`);
  }
};
const load = (rel) => JSON.parse(readFileSync(new URL(rel, import.meta.url), "utf8"));

// 1. hashes
const hashes = load("../tests/golden/hashes.json");
for (const p of hashes.policies) ok(policyCommitment(p.contest, p.who, p.salt, p.policy) === p.commitment, "policy commitment", JSON.stringify(p.policy).slice(0, 60));
for (const e of hashes.exams) ok(examCommitment(e.sponsor, e.salt, e.items) === e.commitment, `exam commitment (${e.name})`);
ok(clean("  a​b \t c<d>  ") === "ab c‹d›", "clean");

// 2. outcomes
const golden = load("../tests/golden/outcomes.json");
let contests = 0;
let champions = 0;
for (const game of golden.games) {
  const owed = new Map();
  for (const row of game.contests) {
    contests++;
    const full = { ...row, entry_list: row.entry_list.map((e) => ({ ...e })) };
    if (row.status === "SETTLED") {
      ok(championOf(full) === row.champion, "champion", `seed ${game.seed} contest ${row.id}: predicted ${championOf(full)}, chain ${row.champion}`);
      if (row.champion >= 0) champions++;
    } else ok(row.champion === -1, "a voided contest has no champion");
    for (const [who, v] of expectedCredits(row)) owed.set(who, (owed.get(who) ?? 0n) + v);
  }
  // refused payable calls are credited back, on top of what the contests pay
  for (const [who, v] of Object.entries(game.refunded ?? {})) owed.set(who.toLowerCase(), (owed.get(who.toLowerCase()) ?? 0n) + BigInt(v));
  const paid = new Map(Object.entries(game.paid).map(([who, v]) => [who.toLowerCase(), BigInt(v)]));
  for (const who of new Set([...owed.keys(), ...paid.keys()])) {
    ok((owed.get(who) ?? 0n) === (paid.get(who) ?? 0n), "payout", `seed ${game.seed} ${who}: predicted ${fmt(owed.get(who) ?? 0n)}, paid ${fmt(paid.get(who) ?? 0n)}`);
  }
}
ok(contests >= 30 && champions >= 5, "the recorded games are rich enough", `${contests} contests, ${champions} with a champion`);

// the small formulas
for (const [n, b, m] of [[4, 2, 3], [5, 3, 4], [6, 3, 5], [7, 4, 6], [8, 4, 6], [9, 5, 7], [10, 5, 8]]) ok(passMark(n, b) === m, `pass mark ${n}/${b}`);
ok(baselineOf(["A", "B", "A", "B", "A", "B"]) === 3, "baseline");
ok(scoreOf(["A", "B", "?"], ["A", "A", "A"]) === 1, "score");

// 3. fees
const calls = [];
const fake = {
  estimateTransactionFees: async (a) => (calls.push(["plain", a]), { distribution: { d: 1 }, feeValue: 5n }),
  estimateTransactionFeesForWrite: async (a) => (calls.push(["write", a]), { distribution: { d: 2 }, messageAllocations: [{ m: 1 }], feeValue: 7n }),
};
ok(JSON.stringify(await feesArg(fake, "legacy", "plain")) === "{}", "a legacy endpoint gets no fees");
let f = await feesArg(fake, "v6", "plain");
ok(f.fees.feeValue === 5n && f.fees.distribution.d === 1 && !("messageAllocations" in f.fees), "plain fees");
ok(calls[0][1].executionBudgetPerRound === 100000000000000000n, "the execution budget is passed");
f = await feesArg(fake, "v6", "message", { address: "0x1", functionName: "collect", args: [] });
ok(f.fees.feeValue === 7n && f.fees.messageAllocations.length === 1, "message fees carry the allocations");
const broken = { ...fake, estimateTransactionFeesForWrite: async () => { throw new Error("would revert"); } };
f = await feesArg(broken, "v6", "message", {});
ok(f.fees.feeValue === 5n, "message fees fall back to the plain estimate");

// receipts
ok(outcome({ consensus_data: { leader_receipt: [{ execution_result: "FINISHED_WITH_RETURN" }] } }).ok === true, "a returned call is a success");
ok(outcome({ consensus_data: { leader_receipt: [{ execution_result: "FINISHED_WITH_ERROR" }] } }).ok === false, "a call that ended in an error is a failure");
ok(outcome({}).ok === false && outcome({}).known === false, "an unreadable receipt is never a success");

// no consensus: waitForDecision returns these too, and the leader's own result may still say success
const leaderSaysFine = { consensus_data: { leader_receipt: [{ execution_result: "SUCCESS" }] } };
for (const status of ["UNDETERMINED", "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT", "CANCELED"]) {
  for (const receipt of [{ status_name: status, ...leaderSaysFine }, { statusName: status, txExecutionResultName: "FINISHED_WITH_RETURN" }]) {
    const out = outcome(receipt);
    ok(out.ok === false && out.noConsensus === true, `${status} is not a success`, JSON.stringify(out));
  }
}
ok(outcome({ statusName: "FINALIZED", resultName: "NO_MAJORITY", ...leaderSaysFine }).ok === false, "a finalized transaction without a majority is not a success");
ok(outcome({ txExecutionResultName: "NONDET_DISAGREE", ...leaderSaysFine }).ok === false, "a disagreement is not a success");
ok(outcome({ status_name: "ACCEPTED", resultName: "MAJORITY_AGREE", ...leaderSaysFine }).ok === true, "an accepted call is a success");

// sending: a second attempt only while the account's nonce shows that the first never left
const sender = (nonces, results) => {
  const log = { sent: 0 };
  const client = { getCurrentNonce: async () => (nonces.length > 1 ? nonces.shift() : nonces[0]) };
  const submit = async () => {
    log.sent++;
    const next = results.shift();
    if (next instanceof Error) throw next;
    return next;
  };
  return { log, run: () => submitOnce(client, "0x1", submit, { pause: async () => {} }) };
};
let t = sender([5], [new Error("dropped"), "0xhash"]);
ok((await t.run()) === "0xhash" && t.log.sent === 2, "a request that never left is sent again");
t = sender([5, 6], [new Error("timed out waiting for the receipt"), "0xsecond"]);
let thrown = await t.run().catch((e) => e);
ok(thrown.maybeSubmitted === true && t.log.sent === 1, "a transaction the node may have taken is not sent twice");
t = sender([5], [new Error("a"), new Error("b"), new Error("c")]);
thrown = await t.run().catch((e) => e);
ok(thrown.message === "c" && !thrown.maybeSubmitted && t.log.sent === 3, "three failures that never left give up with the last error");

// the input rules
const rules = load("../tests/golden/rules.json");
for (const r of rules.exams) ok(examProblem(r.labels, r.exam, r.practice) === r.reason, `exam rule: ${r.name}`, `here "${examProblem(r.labels, r.exam, r.practice)}", contract "${r.reason}"`);
for (const r of rules.policies) ok(policyProblem(r.policy) === r.reason, `policy rule (${r.policy.length} characters)`, `here "${policyProblem(r.policy)}", contract "${r.reason}"`);

console.log(`${passed} checks passed, ${failed} failed (${contests} recorded contests, ${champions} with a champion)`);
process.exit(failed ? 1 : 0);
