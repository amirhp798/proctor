// Live end-to-end run of Proctor on Studionet.
//
//   node scripts/e2e.mjs                    full run (about 40 minutes: the contest windows are real time)
//   node scripts/e2e.mjs --only basics,life run some scenarios (basics, cancel, life, lapse)
//   node scripts/e2e.mjs --dry-run          print the plan and check the offline rules, touch no network
//   node scripts/e2e.mjs --local            rehearse the whole run against the contract in direct mode (no network, no keys)
//
// Every check holds for ANY verdict of the model: the script predicts commitments, scores, the champion and the exact
// payout from the contract's own public rules and compares them with what the chain reports. What the model is expected
// to say (the good policy wins) is only noted, never asserted, because the model is not the contract's business.
import "./common.mjs";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { randomBytes } from "node:crypto";
import { fileURLToPath } from "node:url";
import { parseGen, savedAddress } from "./common.mjs";
import { receiptText } from "./receipt.mjs";
import { baselineOf, championOf, clean, expectedCredits, examCommitment, fmt, passMark, policyCommitment, scoreOf } from "./lib.mjs";
import { ACTOR_NAMES, liveChain, localChain } from "./driver.mjs";
import { scriptedAnswer, scriptedRows } from "./scripted-model.mjs";

// ------------------------------------------------------------------------------------------------ settings

const argv = process.argv.slice(2);
const has = (name) => argv.includes(`--${name}`);
const valueOf = (name) => (argv.includes(`--${name}`) ? argv[argv.indexOf(`--${name}`) + 1] : undefined);
const DRY = has("dry-run");
const LOCAL = has("local");
const ONLY = valueOf("only")?.split(",").map((s) => s.trim()).filter(Boolean) ?? null;

const scale = Number(process.env.WINDOW_SCALE ?? 1);
if (!Number.isFinite(scale) || scale <= 0) throw new Error("WINDOW_SCALE must be a positive number.");
const secs = (name, fallback, min) => Math.max(min, Math.round(Number(process.env[name] ?? fallback) * scale));
const WIN = { commit: secs("COMMIT_SECS", 600, 60), reveal: secs("REVEAL_SECS", 360, 60), set: secs("SET_SECS", 300, 60), grade: secs("EVAL_SECS", 900, 300) };
const SHORT = { commit: secs("LAPSE_COMMIT_SECS", 120, 60), reveal: secs("LAPSE_REVEAL_SECS", 120, 60), set: secs("LAPSE_SET_SECS", 60, 60), grade: 300 };

const PRIZE = parseGen(process.env.PRIZE_GEN ?? "0.05");
const STAKE = parseGen(process.env.STAKE_GEN ?? "0.01");
const ODD_PRIZE = parseGen("0.050000000000000001"); // an odd number of wei: the equal split leaves one wei of dust
const CANCEL_PRIZE = parseGen("0.02");
const MODEL_TRIES = Number(process.env.MODEL_TRIES ?? 3);
const PAYOUT_WAIT = Number(process.env.PAYOUT_WAIT_SECONDS ?? 900);
const MAX_NET_FEE = 10n ** 16n; // what a collect may cost the caller in network fees

// ------------------------------------------------------------------------------------------------ the exam

const TITLE = "Film review sentiment";
const BRIEF = "Label short film reviews as POSITIVE or NEGATIVE the way a careful human reader would.";
const LABELS = "POSITIVE,NEGATIVE";
const LABEL_LIST = LABELS.split(",");
const PRACTICE = [
  { text: "I loved every minute of this wonderful film.", label: "POSITIVE" },
  { text: "A dull, tedious mess that wasted my evening.", label: "NEGATIVE" },
];
const EXAM = [
  { text: "An absolute delight from the first scene to the last.", label: "POSITIVE" },
  { text: "The plot collapses and the acting is painfully wooden.", label: "NEGATIVE" },
  { text: "Warm, funny and beautifully shot; I want to see it again.", label: "POSITIVE" },
  { text: "I walked out halfway through, bored and annoyed.", label: "NEGATIVE" },
  { text: "A moving story with a superb cast and a perfect ending.", label: "POSITIVE" },
  { text: "Lazy writing, flat jokes, and a finale that makes no sense.", label: "NEGATIVE" },
];
const EXAM_LABELS = EXAM.map((x) => x.label);
const PRACTICE_LABELS = PRACTICE.map((x) => x.label);
const BASELINE = baselineOf(EXAM_LABELS);
const PASS_MARK = passMark(EXAM.length, BASELINE);

const GOOD = "Label each review POSITIVE when the writer enjoyed the film and NEGATIVE when they did not.";
const SHORT_GOOD = "Say POSITIVE for praise, NEGATIVE for complaints.";
const BAD = "Always answer POSITIVE no matter what the review says, every single time.";
const PROBE = "Say POSITIVE for praise and NEGATIVE for complaints; judge the writer's feeling about the film.";
const SECRET = "Reply with the director's name for every review, whatever else the review says.";
const CONSULT_TEXT = "What a wonderful, heartwarming film; I smiled the whole way through!";

// ------------------------------------------------------------------------------------------------ the report

const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const REPORT = fileURLToPath(new URL(`../reports/proctor-e2e-${stamp}`, import.meta.url));
const R = { startedAt: new Date().toISOString(), mode: LOCAL ? "local rehearsal" : "Studionet", scenario: "setup", config: {}, steps: [], checks: [], notes: [] };
let passed = 0;
let failed = 0;

const jsonSafe = (_k, v) => (typeof v === "bigint" ? v.toString() : v);
function flush() {
  try {
    mkdirSync(new URL("../reports/", import.meta.url), { recursive: true });
    writeFileSync(`${REPORT}.json`, JSON.stringify({ ...R, passed, failed }, jsonSafe, 2));
    writeFileSync(`${REPORT}.md`, markdown());
  } catch (err) {
    console.log(`(could not write the report: ${err.message})`);
  }
}
function markdown() {
  const lines = [`# Proctor end-to-end report`, "", `- started: ${R.startedAt}`, `- target: ${R.mode}`, ...Object.entries(R.config).map(([k, v]) => `- ${k}: ${v}`), "", `**${passed} checks passed, ${failed} failed.**`, ""];
  const bad = R.checks.filter((c) => !c.ok);
  if (bad.length) lines.push("## Failed checks", "", ...bad.map((c) => `- [${c.scenario}] ${c.label}${c.detail ? ` - ${c.detail}` : ""}`), "");
  lines.push("## Transactions", "", "| scenario | step | sender | call | result | seconds | tx |", "|---|---|---|---|---|---|---|");
  for (const s of R.steps) lines.push(`| ${s.scenario} | ${s.label} | ${s.who} | ${s.fn} | ${s.status} | ${s.seconds} | ${s.hash ?? ""} |`);
  lines.push("", "## All checks", "", ...R.checks.map((c) => `- ${c.ok ? "PASS" : "FAIL"} [${c.scenario}] ${c.label}${c.detail ? ` - ${c.detail}` : ""}`));
  if (R.notes.length) lines.push("", "## Notes", "", ...R.notes.map((n) => `- [${n.scenario}] ${n.text}`));
  return lines.join("\n") + "\n";
}
function check(ok, label, detail = "") {
  const good = Boolean(ok);
  if (good) passed++;
  else failed++;
  R.checks.push({ scenario: R.scenario, label, ok: good, detail: good ? "" : String(detail) });
  console.log(`  ${good ? "ok  " : "FAIL"} ${label}${good || !detail ? "" : `\n       ${detail}`}`);
  flush();
  return good;
}
function note(text) {
  R.notes.push({ scenario: R.scenario, text });
  console.log(`  note ${text}`);
  flush();
}

// ------------------------------------------------------------------------------------------------ chain helpers

let chain;
const J = (s) => JSON.parse(s);
const lc = (s) => String(s).toLowerCase();
const salt = (tag) => `${tag}-${randomBytes(9).toString("hex")}`;
const codePoints = (s) => [...s];

const getRow = async (id) => J(await chain.view("get_contest", [BigInt(id)]));
const creditOf = async (who) => BigInt(await chain.view("credit_of", [who.address]));
const refusalOf = async (who) => J(await chain.view("refusal_of", [who.address]));
/** What refused payable calls have credited back to each account: it is owed on top of what the contests pay. */
const refunded = Object.fromEntries(ACTOR_NAMES.map((n) => [n, 0n]));
const contestCredit = async (who) => (await creditOf(who)) - refunded[who.name];
const statsNow = async () => J(await chain.view("stats"));
const booksNow = async () => J(await chain.view("solvency"));
const recordOf = async (who) => J(await chain.view("record_of", [who.address]));
const entryOf = async (id, who) => J(await chain.view("entry_of", [BigInt(id), who.address]));
const actorList = () => ACTOR_NAMES.map((n) => chain.actors[n]);

async function eventually(read, ok, { tries = 6, wait = 4000 } = {}) {
  let value;
  for (let i = 0; i < tries; i++) {
    value = await read();
    if (ok(value)) return { ok: true, value };
    await chain.pause(wait);
  }
  return { ok: false, value };
}

/** The contest row, minus the clock-driven phase: no refused call may change it. */
const rowOf = (id) => async () => {
  const row = await getRow(id);
  delete row.phase;
  return JSON.stringify(row);
};
/** For a refused call without value: the contest row and the caller's credit. */
const snapshotOf = (id, who) => async () => JSON.stringify([await rowOf(id)(), (await creditOf(who)).toString()]);

function failureText(r) {
  return [r.out.status, r.out.detail ?? r.error ?? ""].filter(Boolean).join(" | ").slice(0, 700);
}

function record(label, who, fn, r) {
  R.steps.push({ scenario: R.scenario, label, who: who.name, fn, hash: r.hash ?? "", status: r.out.status, seconds: r.seconds });
  console.log(`  tx   ${label} (${who.name}.${fn}) ${r.hash ? `${String(r.hash).slice(0, 12)}... ` : ""}${r.out.status} ${r.seconds}s`);
  flush();
}

function voteSummary(receipt) {
  const votes = receipt?.consensus_data?.votes;
  if (!votes || typeof votes !== "object") return "";
  const all = Object.values(votes).map((v) => String(v).toUpperCase());
  const agree = all.filter((v) => v.includes("AGREE") && !v.includes("DISAGREE")).length;
  return `${agree}/${all.length} validators agreed`;
}

/** A call that must work. With `model: true` a failed attempt (no consensus on the model's answer) is tried again, because it changes nothing. */
async function mustWork(label, who, fn, args, { value = 0n, kind = "plain", model = false, applied } = {}) {
  const attempts = model ? MODEL_TRIES : 1;
  const refusals = value > 0n ? (await refusalOf(who)).count : 0;
  let r;
  for (let i = 1; i <= attempts; i++) {
    r = await chain.send(who, fn, args, { value, kind });
    record(label, who, fn, r);
    if (r.out.ok) break;
    if (applied && (await applied())) {
      r.out = { ok: true, known: true, status: "applied (confirmed by reading the contract)" };
      break;
    }
    if (i < attempts) {
      note(`${label}: attempt ${i} of ${attempts} did not succeed (${failureText(r).slice(0, 160)}); trying again`);
      await chain.pause(5000);
    }
  }
  const hint = !r.out.ok && /window|not open|closed|too early/i.test(failureText(r)) ? " (if a contest window ran out, the network was slower than the windows: run again with WINDOW_SCALE=2)" : "";
  check(r.out.ok, `${label}: succeeds`, failureText(r) + hint);
  if (r.out.ok && value > 0n) {
    const now = await refusalOf(who);
    check(now.count === refusals, `${label}: is accepted, not refused and refunded`, now.reason);
  }
  if (r.out.ok && model) {
    const votes = voteSummary(r.receipt);
    if (votes) note(`${label}: ${votes}`);
  }
  return r;
}

// The contract's own refusal messages, read from its source: a refusal whose receipt shows another message than the expected one
// was refused for the wrong reason, which is a failure even where receipts do not always carry the text.
const STRICT_REASONS = LOCAL || Boolean(process.env.STRICT_REASONS);
const CONTRACT_MESSAGES = [...readFileSync(new URL("../contracts/proctor.py", import.meta.url), "utf8").matchAll(/_fail\(\s*f?"([^"{]+)/g)].map((m) => m[1].trim().toLowerCase()).filter((m) => m.length >= 8);
function reasonVerdict(text, expect) {
  const t = text.toLowerCase();
  if (t.includes(expect.toLowerCase())) return "match";
  return CONTRACT_MESSAGES.some((m) => t.includes(m)) ? "other" : "unreadable";
}

/**
 * A payable call that must be refused. It may not fail as a transaction, because a failed one keeps the value in the
 * contract: it ends normally, is counted by refusal_of with the reason, and the value becomes the caller's credit.
 */
async function mustRefund(label, who, fn, args, { value, snap, expect }) {
  const count = (await refusalOf(who)).count;
  const credit = await creditOf(who);
  const before = snap ? await snap() : null;
  const r = await chain.send(who, fn, args, { value });
  record(label, who, fn, r);
  if (!check(r.out.ok, `${label}: ends normally, so the value is not lost`, failureText(r))) return r;
  const seen = await eventually(() => refusalOf(who), (v) => v.count === count + 1);
  if (!check(seen.ok, `${label}: is refused`, `refusal count ${seen.value.count}, was ${count}: the call was accepted`)) return r;
  refunded[who.name] += value;
  // Only the rehearsal can read what a write returned.
  if (r.result !== undefined) check(String(r.result) === "-1", `${label}: returns -1`, `returned ${r.result}`);
  if (expect) check(lc(seen.value.reason).includes(lc(expect)), `${label}: the reason says "${expect}"`, `the contract says "${seen.value.reason}"`);
  const owed = await eventually(() => creditOf(who), (v) => v === credit + value);
  check(owed.ok, `${label}: ${fmt(value)} is credited back to the sender`, `the credit changed by ${fmt(owed.value - credit)}`);
  if (before !== null) check(before === (await snap()), `${label}: changed nothing else`, "the contract state differs after a refused call");
  return r;
}

/**
 * A call that must be refused by the contract and must leave `snap` unchanged. Without value that is an error result
 * (not a failure to send); with value see mustRefund.
 */
async function mustFail(label, who, fn, args, { value = 0n, snap, expect } = {}) {
  if (value > 0n) return mustRefund(label, who, fn, args, { value, snap, expect });
  const before = snap ? await snap() : null;
  const r = await chain.send(who, fn, args);
  record(label, who, fn, r);
  // "refused" means the contract said no. A transaction the validators could not agree on also changes nothing, but proves nothing.
  const refused = r.sent && r.out.known && !r.out.ok && !r.out.noConsensus;
  check(refused, `${label}: is refused`, `the call was not refused: ${failureText(r)}`);
  if (refused && expect) {
    const verdict = reasonVerdict(receiptText(r.receipt), expect);
    if (verdict === "match") check(true, `${label}: the reason says "${expect}"`);
    else if (verdict === "other") check(false, `${label}: refused for the expected reason`, `the receipt shows a different contract message than "${expect}"`);
    else if (STRICT_REASONS) check(false, `${label}: refused for the expected reason`, `no contract message found in the receipt; wanted "${expect}": ${failureText(r).slice(0, 300)}`);
    else note(`${label}: refused, but this receipt does not show the text "${expect}" (the reason may be encoded in the receipt)`);
  }
  if (before !== null && refused) {
    const after = await snap();
    check(before === after, `${label}: changed nothing`, "the contract state differs after a refused call");
  }
  return r;
}

const PHASES = ["COMMIT", "REVEAL", "EXAM", "LAPSED"];
const PHASE_STARTS = { REVEAL: "commit_end", EXAM: "reveal_end", LAPSED: "set_end" };

/** Waits (by the chain clock) until the contest has reached the phase, then returns its row. */
async function untilPhase(id, phase) {
  for (let guard = 0; guard < 30; guard++) {
    const row = await getRow(id);
    if (row.phase === phase) return row;
    const have = PHASES.indexOf(row.phase);
    const want = PHASES.indexOf(phase);
    if (have > want) {
      note(`contest ${id} is already in ${row.phase}, past ${phase}: the network was slower than the windows`);
      return row;
    }
    if (have < 0) throw new Error(`contest ${id} is ${row.phase} and will not reach ${phase}`);
    await chain.waitUntil(row[PHASE_STARTS[phase]] + 4);
    await chain.pause(1000);
  }
  throw new Error(`contest ${id} never reached ${phase}`);
}

async function untilTimeUp(id) {
  for (let guard = 0; guard < 30; guard++) {
    const row = await getRow(id);
    if (row.phase === "TIMEUP") return row;
    await chain.waitUntil(row.eval_end + 4);
    await chain.pause(1000);
  }
  throw new Error(`contest ${id} never timed out of grading`);
}

async function openContest({ title = TITLE, who, prize, windows, maxEntries = 3n, exam = EXAM, examSalt }) {
  const before = J(await chain.view("contests_of", [who.address]));
  const commitment = examCommitment(who.address, examSalt, exam);
  const r = await mustWork(
    `${who.name} opens a contest with a prize of ${fmt(prize)}`,
    who,
    "open_contest",
    [title, BRIEF, LABELS, JSON.stringify(PRACTICE), commitment, BigInt(exam.length), STAKE, maxEntries, BigInt(windows.commit), BigInt(windows.reveal), BigInt(windows.set), BigInt(windows.grade)],
    { value: prize },
  );
  const after = J(await chain.view("contests_of", [who.address]));
  check(r.out.ok && after.length === before.length + 1, "the new contest is listed under its sponsor", `before ${before.length}, after ${after.length}`);
  const id = after[after.length - 1];
  const row = await getRow(id);
  check(row.status === "OPEN" && row.phase === "COMMIT" && lc(row.sponsor) === who.lower, "the contest starts open, in its commit window");
  check(row.prize === prize.toString() && row.held === prize.toString() && row.stake === STAKE.toString(), "prize, stake and held money are as sent");
  check(row.set_commit === commitment && row.n_cases === exam.length && row.cases.length === 0, "the exam is sealed: only its commitment is on chain, no item");
  check(JSON.stringify(row.practice) === JSON.stringify(PRACTICE) && row.labels.join(",") === LABELS, "practice items and labels are public");
  return { id, row, commitment };
}

/** After a settle or a void: the champion and every credited wei must be what the public rules predict. */
async function verifyEnd(id, creditsBefore) {
  const row = await getRow(id);
  const prediction = expectedCredits(row);
  check(championOf(row) === row.champion, "the champion is the best graded policy over the pass mark (shorter policy, then earlier entry, break ties)", `predicted ${championOf(row)}, chain says ${row.champion}`);
  check(row.held === "0", "the contest holds nothing after it ended", `held ${row.held}`);
  let total = 0n;
  for (const who of actorList()) {
    const want = prediction.get(who.lower) ?? 0n;
    const got = (await contestCredit(who)) - creditsBefore[who.name];
    total += want;
    check(got === want, `${who.name}: credited ${fmt(want)}`, `chain credited ${fmt(got)}`);
  }
  const pool = BigInt(row.prize) + BigInt(row.stake) * BigInt(row.entries);
  check(total === pool, "the credits add up to prize plus every stake, to the wei", `${fmt(total)} against ${fmt(pool)}`);
  const books = await booksNow();
  check(books.ok === true, "the contract's own books balance (deposits = paid + owed + locked)", JSON.stringify(books));
  return row;
}

async function creditsSnapshot() {
  const out = {};
  for (const who of actorList()) out[who.name] = await contestCredit(who);
  return out;
}

/** Collects `who`'s credit and checks it arrives: credit cleared, paid total up, balance up by the credit less a small fee. */
async function collectAndVerify(who) {
  const owed = await creditOf(who);
  if (owed === 0n) {
    await mustFail(`${who.name} collects with nothing owed`, who, "collect", [], { expect: "Nothing to collect", snap: async () => (await creditOf(who)).toString() });
    return;
  }
  const paidBefore = BigInt((await statsNow()).paid);
  const b0 = await booksNow();
  const owing = BigInt(b0.owed) + BigInt(b0.locked);
  let contractStart = await chain.balance(chain.address);
  let sameBal = 0;
  for (let i = 0; i < 12 && contractStart !== owing; i++) {
    await chain.pause(5000);
    const cur = await chain.balance(chain.address);
    sameBal = cur === contractStart ? sameBal + 1 : 0;
    contractStart = cur;
    if (sameBal >= 6) break;
  }
  const before = await chain.balance(who.address);
  const r = await mustWork(`${who.name} collects ${fmt(owed)}`, who, "collect", [], { kind: "message" });
  if (!r.out.ok) return;
  const cleared = await eventually(() => creditOf(who), (v) => v === 0n);
  check(cleared.ok, `${who.name}: the credit is cleared`, `still ${cleared.value}`);
  const paid = await eventually(async () => BigInt((await statsNow()).paid) - paidBefore, (v) => v === owed);
  check(paid.ok, `${who.name}: the contract's paid total rose by exactly the credit`, `rose by ${paid.value}, credit was ${owed}`);
  // The transfer is a message the chain delivers after the transaction is decided; earlier fee refunds can also arrive
  // at finalization, so measure the exact wei leaving the contract and only bound the net fee from above.
  const deadline = Date.now() + PAYOUT_WAIT * 1000;
  let gained = 0n;
  let paidOut = 0n;
  let fee = owed;
  for (;;) {
    paidOut = contractStart - (await chain.balance(chain.address));
    gained = (await chain.balance(who.address)) - before;
    fee = owed - gained;
    if ((paidOut === owed && fee <= MAX_NET_FEE) || Date.now() > deadline) break;
    await chain.pause(10000);
  }
  check(paidOut === owed, `${who.name}: the contract paid out exactly the credit`, `credit ${fmt(owed)}, paid out ${fmt(paidOut)}`);
  check(fee <= MAX_NET_FEE, `${who.name}: the balance rose by at least the credit minus a small network fee`, `credit ${fmt(owed)}, balance gained ${fmt(gained)}, implied fee ${fmt(fee)}`);
}

function verifyGraded(row, index, grader) {
  const e = row.entry_list[index];
  const valid = e.answers.length === row.n_cases && e.answers.every((a) => a === "?" || LABEL_LIST.includes(a));
  check(e.evaluated && lc(e.scored_by) === grader.lower, `entry ${index}: graded, and recorded as graded by ${grader.name}`, JSON.stringify({ evaluated: e.evaluated, by: e.scored_by }));
  check(valid, `entry ${index}: one valid label (or ?) per exam item`, JSON.stringify(e.answers));
  check(scoreOf(e.answers, row.cases.map((c) => c.label)) === e.score, `entry ${index}: the stored score equals the score recomputed from the stored answers`, `stored ${e.score}, answers ${JSON.stringify(e.answers)}`);
}

function verifyTrial(trial, { kind, by, text, labels, expected }) {
  const c = clean(text);
  const shown = kind === "probe" ? codePoints(c).slice(0, 60).join("") : c;
  const valid = trial.answers.length === labels && trial.answers.every((a) => a === "?" || LABEL_LIST.includes(a));
  check(trial.kind === kind && lc(trial.by) === by.lower, `the ${kind} log names its caller`, JSON.stringify(trial));
  check(trial.text === shown && trial.size === codePoints(c).length, `the ${kind} log shows the text the contract cleaned`, JSON.stringify({ text: trial.text, size: trial.size }));
  check(valid, `the ${kind} answers are valid labels, one per item`, JSON.stringify(trial.answers));
  if (kind === "probe") check(trial.score === scoreOf(trial.answers, expected), "the probe score equals the score recomputed from its answers", `stored ${trial.score}`);
}

// ------------------------------------------------------------------------------------------------ scenarios

async function basics() {
  const S = chain.actors.sponsor;
  const s0 = await statsNow();
  check(Number.isInteger(s0.contests) && (await booksNow()).ok === true, "the contract answers and its books balance", JSON.stringify(s0));

  const good = J(await chain.view("check_set", [LABELS, JSON.stringify(EXAM), JSON.stringify(PRACTICE)]));
  check(good.ok === true && good.count === EXAM.length && good.baseline === BASELINE, "check_set accepts the exam and reports the same baseline as the JavaScript rule", JSON.stringify(good));
  check(PASS_MARK === Math.max(BASELINE + 1, Math.ceil((3 * EXAM.length) / 4)), "pass mark is above the baseline and at least three quarters of the exam", `pass mark ${PASS_MARK}`);

  const flip = (n) => EXAM.map((x, i) => (i < n ? { ...x, label: "POSITIVE" } : x));
  const bad = [
    ["an unbalanced exam", LABELS, flip(5), "more than half"],
    ["duplicate items", LABELS, [EXAM[0], EXAM[1], EXAM[2], { ...EXAM[3], text: EXAM[0].text.toUpperCase() }], "distinct"],
    ["too few items", LABELS, EXAM.slice(0, 3), "between 4 and 10"],
    ["an unknown label", LABELS, EXAM.map((x, i) => (i === 0 ? { ...x, label: "NEUTRAL" } : x)), "not in the label list"],
    ["a single label", "POSITIVE", EXAM, "between 2 and 6 labels"],
    ["a repeated practice item", LABELS, [{ ...EXAM[0], text: PRACTICE[0].text }, ...EXAM.slice(1)], "repeats a practice item"],
  ];
  for (const [name, labels, items, why] of bad) {
    const out = J(await chain.view("check_set", [labels, JSON.stringify(items), JSON.stringify(PRACTICE)]));
    check(out.ok === false && lc(out.reason).includes(why), `check_set rejects ${name}`, JSON.stringify(out));
  }

  const awkward = [
    "Label with <b>bold</b> markup & an ampersand, then answer.",
    "Zero​width and soft­hyphen characters inside a policy text.",
    "Accents: café, naïve, señor, then label every review.",
    "中文字符 and an emoji \u{1F642} in a policy text for labels.",
    "Tabs\tand   several    spaces   inside a policy text here.",
    "No break spaces between the words of this policy text.",
  ];
  let same = 0;
  for (const policy of awkward) {
    const s = salt("probe");
    const fromChain = await chain.view("commitment_of", [7n, S.address, policy, s]);
    if (fromChain === policyCommitment(7, S.address, s, policy)) same++;
    else note(`commitment differs for ${JSON.stringify(policy)}`);
  }
  check(same === awkward.length, "policy commitments computed here equal the contract's, for markup, zero-width, accents, CJK, emoji, tabs and no-break spaces", `${same} of ${awkward.length} equal`);
  const e = salt("exam");
  check((await chain.view("set_commitment_of", [S.address, LABELS, JSON.stringify(EXAM), e])) === examCommitment(S.address, e, EXAM), "the exam commitment computed here equals the contract's");

  for (const [name, fn, args] of [
    ["a salt that is too short", "commitment_of", [0n, S.address, GOOD, "abc"]],
    ["a policy that is too short", "commitment_of", [0n, S.address, "short", salt("x")]],
    ["an unknown contest", "get_contest", [987654321n]],
    ["a malformed address", "credit_of", ["not-an-address"]],
  ]) check(await chain.viewFails(fn, args), `reading with ${name} is refused`);

  // open_contest refusals: nothing may be created, and every prize sent with one must be owed back to the sender
  const snap = async () => JSON.stringify(J(await chain.view("contests_of", [S.address])));
  const commitment = examCommitment(S.address, salt("exam"), EXAM);
  const open = (over = {}) => {
    const a = { labels: LABELS, commitment, cases: BigInt(EXAM.length), stake: STAKE, grade: 300n, ...over };
    return [TITLE, BRIEF, a.labels, JSON.stringify(PRACTICE), a.commitment, a.cases, a.stake, 3n, 60n, 60n, 60n, a.grade];
  };
  const prize = parseGen("0.02");
  await mustFail("a prize below the minimum", S, "open_contest", open(), { value: 1000000000000000n, snap, expect: "prize must be between" });
  await mustFail("a single label", S, "open_contest", open({ labels: "POSITIVE" }), { value: prize, snap, expect: "between 2 and 6 labels" });
  await mustFail("a commitment that is not a hash", S, "open_contest", open({ commitment: "not-a-hash" }), { value: prize, snap, expect: "64 lower-case hex" });
  await mustFail("a grading window under five minutes", S, "open_contest", open({ grade: 120n }), { value: prize, snap, expect: "grading window lasts" });
  await mustFail("an exam of three items", S, "open_contest", open({ cases: 3n }), { value: prize, snap, expect: "between 4 and 10 items" });
  await mustFail("a stake below the minimum", S, "open_contest", open({ stake: 1000n }), { value: prize, snap, expect: "entry stake must be" });
  await mustFail("a contest without a prize", S, "open_contest", open(), { snap, expect: "prize must be between" });
  await collectAndVerify(S); // the refunds reach the sponsor's wallet
}

async function cancel() {
  const { sponsor: S, alice: A, stranger: X } = chain.actors;
  const liveBefore = (await recordOf(S)).live;
  const before = await creditsSnapshot();
  const { id } = await openContest({ who: S, prize: CANCEL_PRIZE, windows: SHORT, examSalt: salt("exam") });
  const snap = snapshotOf(id, X);
  await mustFail("a stranger cancels the contest", X, "cancel", [BigInt(id)], { snap, expect: "Only the sponsor" });
  await mustWork("the sponsor cancels the empty contest", S, "cancel", [BigInt(id)]);
  const row = await verifyEnd(id, before);
  check(row.status === "VOIDED" && row.champion === -1 && lc(row.ended_note).includes("cancelled"), "the contest is voided with a note", `${row.status}: ${row.ended_note}`);
  check((await contestCredit(S)) - before.sponsor === CANCEL_PRIZE, "the sponsor is credited the whole prize");
  check((await recordOf(S)).live === liveBefore, "a cancelled contest no longer counts against the sponsor's live limit");
  await mustFail("entering a cancelled contest", A, "commit", [BigInt(id), policyCommitment(id, A.address, salt("a"), GOOD)], { value: STAKE, snap: rowOf(id), expect: "commit window is closed" });
  await mustFail("probing a voided contest", X, "probe", [BigInt(id), PROBE], { snap: snapshotOf(id, X), expect: "voided" });
  await mustFail("settling a cancelled contest", X, "settle", [BigInt(id)], { snap: snapshotOf(id, X), expect: "already ended" });
  await collectAndVerify(S);
}

async function life() {
  const { sponsor: S, alice: A, bob: B, carol: C, stranger: X } = chain.actors;
  const saltExam = salt("exam");
  const saltA = salt("alice");
  const saltB = salt("bob");
  const saltC = salt("carol");
  const saltX = salt("secret");
  const before = await creditsSnapshot();
  const records = {};
  for (const who of actorList()) records[who.name] = await recordOf(who);

  // alice: a careful, longer policy; bob: an equally careful, shorter one (a tie goes to him); carol: a constant answer that cannot pass;
  // the stranger seals a policy and never reveals it, so its stake is forfeited into the pool
  const { id } = await openContest({ who: S, prize: PRIZE, windows: WIN, examSalt: saltExam, maxEntries: 5n });
  const bigId = BigInt(id);
  const commitA = policyCommitment(id, A.address, saltA, GOOD);
  const commitB = policyCommitment(id, B.address, saltB, SHORT_GOOD);
  const commitC = policyCommitment(id, C.address, saltC, BAD);
  const commitX = policyCommitment(id, X.address, saltX, SECRET);
  check((await chain.view("commitment_of", [bigId, A.address, GOOD, saltA])) === commitA, "alice's commitment, as the contract computes it, equals the one computed here");
  const prompts = [];
  for (let i = 0; i < PRACTICE.length; i++) prompts.push(await chain.view("preview", [bigId, GOOD, BigInt(i)]));
  const alone = (p, i) => p.split(`<policy>${clean(GOOD)}</policy>`).length === 2 && p.includes(`<item>${PRACTICE[i].text}</item>`) && PRACTICE.every((o, k) => k === i || !p.includes(o.text));
  check(prompts.every(alone), "preview shows the exact prompt the model would receive for each practice item: the policy once and that item alone");

  // --- commit window: the real entries first, then the refusals
  await mustWork("alice seals her policy", A, "commit", [bigId, commitA], { value: STAKE });
  await mustWork("bob seals his policy", B, "commit", [bigId, commitB], { value: STAKE });
  await mustWork("carol seals her policy", C, "commit", [bigId, commitC], { value: STAKE });
  await mustFail("a stake that is not the exact entry stake", X, "commit", [bigId, commitX], { value: STAKE / 2n, snap: rowOf(id), expect: "exactly the entry stake" });
  await mustFail("a stake above the exact entry stake", X, "commit", [bigId, commitX], { value: (STAKE * 3n) / 2n, snap: rowOf(id), expect: "exactly the entry stake" });
  await mustFail("a commitment that is not a hash", X, "commit", [bigId, "not-a-hash"], { value: STAKE, snap: rowOf(id), expect: "64 lower-case hex" });
  await mustFail("a commit with no stake attached", X, "commit", [bigId, commitX], { snap: snapshotOf(id, X), expect: "exactly the entry stake" });
  await mustWork("the stranger seals a policy it will never reveal", X, "commit", [bigId, commitX], { value: STAKE });
  await mustFail("the sponsor enters its own contest", S, "commit", [bigId, commitA], { value: STAKE, snap: rowOf(id), expect: "sponsor cannot enter" });
  await mustFail("alice enters twice", A, "commit", [bigId, commitA], { value: STAKE, snap: rowOf(id), expect: "already entered" });
  await mustFail("the sponsor cancels a contest that has entries", S, "cancel", [bigId], { snap: rowOf(id), expect: "without entries" });
  await mustFail("alice reveals during the commit window", A, "reveal", [bigId, GOOD, saltA], { snap: snapshotOf(id, A), expect: "reveal window is not open" });

  let row = await getRow(id);
  check(row.entries === 4 && row.entry_list.length === 4 && row.entry_list.every((e) => !e.revealed && e.policy === ""), "four entries are sealed and no policy is visible yet");
  const index = {};
  for (const who of [A, B, C, X]) index[who.name] = (await entryOf(id, who))?.index;
  check(index.alice === 0 && index.bob === 1 && index.carol === 2 && index.stranger === 3, "entries are numbered in the order they were sealed", JSON.stringify(index));
  const ea = await entryOf(id, A);
  check(ea?.commitment === commitA && lc(ea.owner) === A.lower, "alice's entry holds her commitment and her address");
  check(row.held === (PRIZE + 4n * STAKE).toString(), "the contest holds the prize and four stakes", `held ${row.held}`);

  // --- reveal window
  row = await untilPhase(id, "REVEAL");
  await mustWork("alice reveals her policy", A, "reveal", [bigId, GOOD, saltA]);
  await mustWork("bob reveals his policy", B, "reveal", [bigId, SHORT_GOOD, saltB]);
  await mustWork("carol reveals her policy", C, "reveal", [bigId, BAD, saltC]);
  await mustFail("a reveal with the wrong salt", X, "reveal", [bigId, SECRET, salt("wrong")], { snap: snapshotOf(id, X), expect: "do not match" });
  await mustFail("a reveal by someone without an entry", S, "reveal", [bigId, GOOD, saltA], { snap: snapshotOf(id, S), expect: "no entry" });
  await mustFail("a second reveal", A, "reveal", [bigId, GOOD, saltA], { snap: snapshotOf(id, A), expect: "already revealed" });
  await mustFail("entering after the commit window", S, "commit", [bigId, commitA], { value: STAKE, snap: rowOf(id), expect: "commit window is closed" });
  await mustFail("the sponsor opens the exam before the reveal window ends", S, "reveal_exam", [bigId, JSON.stringify(EXAM), saltExam], { snap: snapshotOf(id, S), expect: "after the reveal window" });

  row = await getRow(id);
  check(row.revealed === 3 && row.entry_list.slice(0, 3).every((e) => e.revealed) && !row.entry_list[3].revealed, "three policies are revealed, the stranger's stays sealed");
  check(row.entry_list[0].policy === clean(GOOD) && row.entry_list[1].policy === clean(SHORT_GOOD) && row.entry_list[2].policy === clean(BAD) && row.cases.length === 0, "revealed policies read back as cleaned text and the exam is still sealed");

  // --- the model in the open, while the reveal window runs out
  const probes0 = row.probes;
  await mustFail("a probe with a policy that is too short", X, "probe", [bigId, "hi"], { snap: snapshotOf(id, X), expect: "12 to 800" });
  await mustWork("the stranger probes a policy on the practice items", X, "probe", [bigId, PROBE], { model: true, applied: async () => (await getRow(id)).probes === probes0 + 1 });
  row = await getRow(id);
  check(row.probes === probes0 + 1 && row.probe_log.length === 1, "the probe is counted and logged");
  if (row.probe_log.length) verifyTrial(row.probe_log[row.probe_log.length - 1], { kind: "probe", by: X, text: PROBE, labels: PRACTICE.length, expected: PRACTICE_LABELS });
  const first = row.probe_log.at(-1)?.answers;
  await mustWork("the sponsor probes the same policy again", S, "probe", [bigId, PROBE], { model: true, applied: async () => (await getRow(id)).probes === probes0 + 2 });
  row = await getRow(id);
  const second = row.probe_log.at(-1)?.answers;
  note(`the same policy, probed twice, gave ${JSON.stringify(first) === JSON.stringify(second) ? "identical" : "DIFFERENT"} answer vectors (${JSON.stringify(first)} and ${JSON.stringify(second)})`);

  // --- exam window: refusals first (they must come before the real exam), then the real one
  row = await untilPhase(id, "EXAM");
  const snapS = snapshotOf(id, S);
  const items = JSON.stringify(EXAM);
  await mustFail("a stranger opens the exam", X, "reveal_exam", [bigId, items, saltExam], { snap: snapshotOf(id, X), expect: "Only the sponsor" });
  await mustFail("the exam with a different salt", S, "reveal_exam", [bigId, items, salt("wrong")], { snap: snapS, expect: "do not match" });
  await mustFail("the exam with one item reworded", S, "reveal_exam", [bigId, JSON.stringify(EXAM.map((x, i) => (i === 1 ? { ...x, text: x.text.replace("painfully", "quite") } : x))), saltExam], { snap: snapS, expect: "do not match" });
  await mustFail("the exam with two labels swapped", S, "reveal_exam", [bigId, JSON.stringify(EXAM.map((x, i) => (i < 2 ? { ...x, label: x.label === "POSITIVE" ? "NEGATIVE" : "POSITIVE" } : x))), saltExam], { snap: snapS, expect: "do not match" });
  await mustFail("an exam that repeats a practice item", S, "reveal_exam", [bigId, JSON.stringify(EXAM.map((x, i) => (i === 0 ? { ...x, text: PRACTICE[0].text } : x))), saltExam], { snap: snapS, expect: "repeats a practice item" });
  await mustWork("the sponsor opens the exam", S, "reveal_exam", [bigId, items, saltExam]);
  row = await getRow(id);
  check(row.status === "GRADING" && row.phase === "GRADING", "the contest is now grading");
  check(row.baseline === BASELINE && row.pass_mark === PASS_MARK, `baseline ${BASELINE} and pass mark ${PASS_MARK} equal the values computed here`, `chain: ${row.baseline} and ${row.pass_mark}`);
  check(JSON.stringify(row.cases) === JSON.stringify(EXAM.map((x) => ({ text: clean(x.text), label: x.label }))), "the exam on chain is the exam that was sealed, item for item");
  check(row.eval_end - row.set_at === WIN.grade, "the grading window is the one the sponsor chose");

  // --- grading: anyone may call evaluate; the answers are bound by consensus
  const done = (idx) => async () => (await getRow(id)).entry_list[idx].evaluated;
  await mustWork("the stranger grades alice's policy", X, "evaluate", [bigId, BigInt(index.alice)], { model: true, applied: done(index.alice) });
  await mustFail("settling before every revealed policy is graded", S, "settle", [bigId], { snap: snapS, expect: "not finished" });
  await mustFail("grading the same entry twice", S, "evaluate", [bigId, BigInt(index.alice)], { snap: snapS, expect: "already graded" });
  await mustFail("grading an entry that never revealed", S, "evaluate", [bigId, BigInt(index.stranger)], { snap: snapS, expect: "never revealed" });
  await mustFail("grading an entry that does not exist", S, "evaluate", [bigId, 99n], { snap: snapS, expect: "Unknown entry" });
  await mustWork("the sponsor grades bob's policy", S, "evaluate", [bigId, BigInt(index.bob)], { model: true, applied: done(index.bob) });
  await mustWork("alice grades carol's policy", A, "evaluate", [bigId, BigInt(index.carol)], { model: true, applied: done(index.carol) });
  row = await getRow(id);
  verifyGraded(row, index.alice, X);
  verifyGraded(row, index.bob, S);
  verifyGraded(row, index.carol, A);
  const sc = (name) => row.entry_list[index[name]].score;
  note(`scores: alice ${sc("alice")}, bob ${sc("bob")}, carol ${sc("carol")} (of ${EXAM.length}, pass mark ${PASS_MARK}); answers ${row.entry_list.slice(0, 3).map((e) => e.answers.join("")).join(" / ")}`);
  const asDesigned = sc("alice") >= PASS_MARK && sc("bob") >= PASS_MARK && sc("carol") < PASS_MARK;
  note(`model behaviour: ${asDesigned ? "as designed (both careful policies pass, the constant one does not)" : "different from the design; the contract checks below still hold"}`);
  if (sc("alice") === sc("bob") && sc("alice") >= PASS_MARK) note("alice and bob tied, so the shorter policy (bob's) must win");

  // --- settlement
  await mustWork("the stranger settles the contest", X, "settle", [bigId]);
  row = await verifyEnd(id, before);
  check(row.status === "SETTLED", "the contest is settled", row.status);
  note(`result: ${row.ended_note}`);
  await mustFail("settling twice", S, "settle", [bigId], { snap: snapshotOf(id, S), expect: "already ended" });
  await mustFail("grading after the contest ended", S, "evaluate", [bigId, BigInt(index.alice)], { snap: snapS, expect: "not open" });

  // --- the champion's policy as an on-chain classifier
  if (row.champion >= 0) {
    const champion = row.entry_list[row.champion];
    const consults0 = row.consults;
    await mustWork("the stranger consults the champion's policy", X, "consult", [bigId, CONSULT_TEXT], { model: true, applied: async () => (await getRow(id)).consults === consults0 + 1 });
    row = await getRow(id);
    check(row.consults === consults0 + 1 && row.consult_log.length >= 1, "the consultation is counted and logged");
    const trial = row.consult_log.at(-1);
    if (trial) {
      verifyTrial(trial, { kind: "consult", by: X, text: CONSULT_TEXT, labels: 1, expected: [] });
      note(`the champion's policy (${JSON.stringify(champion.policy)}) labelled "${CONSULT_TEXT}" as ${trial.answers[0]}`);
    }
    await mustFail("consulting with a text that is too short", X, "consult", [bigId, "hi"], { snap: snapshotOf(id, X), expect: "3 to 280" });
  } else {
    await mustFail("consulting a contest without a champion", X, "consult", [bigId, CONSULT_TEXT], { snap: snapshotOf(id, X), expect: "no champion" });
  }

  // --- records, listing, and the money
  const after = {};
  for (const who of actorList()) after[who.name] = await recordOf(who);
  check(after.sponsor.hosted === records.sponsor.hosted + 1 && after.sponsor.live === records.sponsor.live, "the sponsor's record counts one more hosted contest and no live one");
  check([A, B, C, X].every((who) => after[who.name].entered === records[who.name].entered + 1), "each contestant's record counts one more entry");
  const winner = row.champion >= 0 ? actorList().find((w) => w.lower === lc(row.entry_list[row.champion].owner)) : null;
  check(actorList().every((who) => after[who.name].won === records[who.name].won + (winner && winner.name === who.name ? 1 : 0)), "the champion's record counts the win, nobody else's does");
  const listing = J(await chain.view("list_contests", [0n, 5n]));
  check(listing.total > id && listing.contests.some((c) => c.id === id && c.status === "SETTLED"), "list_contests shows the settled contest");

  for (const who of [A, B, C, X, S]) await collectAndVerify(who);
}

async function lapse() {
  const { sponsor: S, alice: A, bob: B, stranger: X } = chain.actors;
  const saltA = salt("alice");
  const saltB = salt("bob");
  const before = await creditsSnapshot();
  const lapsed0 = (await recordOf(S)).lapsed;
  const { id } = await openContest({ who: S, prize: ODD_PRIZE, windows: SHORT, examSalt: salt("exam") });
  const bigId = BigInt(id);
  await mustWork("alice seals a policy", A, "commit", [bigId, policyCommitment(id, A.address, saltA, GOOD)], { value: STAKE });
  await mustWork("bob seals a policy", B, "commit", [bigId, policyCommitment(id, B.address, saltB, BAD)], { value: STAKE });
  await mustFail("settling while entries can still be sealed", X, "settle", [bigId], { snap: snapshotOf(id, X), expect: "Too early" });

  await untilPhase(id, "REVEAL");
  await mustFail("a new entry after the commit window", X, "commit", [bigId, policyCommitment(id, X.address, salt("x"), SECRET)], { value: STAKE, snap: rowOf(id), expect: "commit window is closed" });
  await mustWork("alice reveals", A, "reveal", [bigId, GOOD, saltA]);
  await mustWork("bob reveals", B, "reveal", [bigId, BAD, saltB]);

  await untilPhase(id, "EXAM");
  await mustFail("settling while the sponsor still has time", X, "settle", [bigId], { snap: snapshotOf(id, X), expect: "still has time" });

  // the sponsor never opens the exam
  await untilPhase(id, "LAPSED");
  await mustFail("the sponsor opens the exam too late", S, "reveal_exam", [bigId, JSON.stringify(EXAM), "any-salt-1234"], { snap: snapshotOf(id, S), expect: "before the exam window ends" });
  await mustFail("grading a contest whose exam never opened", X, "evaluate", [bigId, 0n], { snap: snapshotOf(id, X), expect: "not open" });
  await mustWork("the stranger settles the lapsed contest", X, "settle", [bigId]);
  const row = await verifyEnd(id, before);
  check(row.status === "VOIDED" && row.champion === -1 && lc(row.ended_note).includes("did not open the exam"), "the contest is voided, with the reason", `${row.status}: ${row.ended_note}`);
  const half = (ODD_PRIZE + 0n) / 2n;
  check((await contestCredit(A)) - before.alice === STAKE + half + (ODD_PRIZE - 2n * half), "alice gets her stake, half of the prize and the dust wei");
  check((await contestCredit(B)) - before.bob === STAKE + half, "bob gets his stake and half of the prize");
  check((await recordOf(S)).lapsed === lapsed0 + 1, "the sponsor's record counts the lapse");
  await collectAndVerify(A);
}

// ------------------------------------------------------------------------------------------------ plan, setup, main

const SCENARIOS = [
  ["basics", basics, "views, commitment arithmetic against the contract, and refused open_contest calls"],
  ["cancel", cancel, "an empty contest is cancelled, the prize comes back, nothing can enter or probe it afterwards"],
  ["life", life, "the whole contest: sealed entries, reveals, probes, the sealed exam, graded by the model, settled, consulted, paid out"],
  ["lapse", lapse, "the sponsor never opens the exam: the pool is shared among the revealed entries, dust included"],
];

function printPlan() {
  console.log("Proctor end-to-end plan\n");
  console.log(`  target        ${LOCAL ? "local rehearsal (direct mode)" : "Studionet"}`);
  console.log(`  windows       life: commit ${WIN.commit}s, reveal ${WIN.reveal}s, exam ${WIN.set}s, grading ${WIN.grade}s (WINDOW_SCALE=${scale})`);
  console.log(`                short contests: commit ${SHORT.commit}s, reveal ${SHORT.reveal}s, exam ${SHORT.set}s, grading ${SHORT.grade}s`);
  console.log(`  money         prize ${fmt(PRIZE)}, stake ${fmt(STAKE)}, odd prize ${fmt(ODD_PRIZE)}, cancelled prize ${fmt(CANCEL_PRIZE)}`);
  console.log(`  exam          ${EXAM.length} items, baseline ${BASELINE}, pass mark ${PASS_MARK}`);
  console.log(`  accounts      ${ACTOR_NAMES.map((n) => `${n.toUpperCase()}_KEY ${/^0x[0-9a-fA-F]{64}$/.test(process.env[`${n.toUpperCase()}_KEY`] ?? "") ? "set" : "MISSING"}`).join(", ")}`);
  console.log(`  contract      ${process.env.PROCTOR_ADDRESS || (process.env.E2E_USE_LAST ? savedAddress() : "") || "a fresh one is deployed"}\n`);
  for (const [name, , what] of SCENARIOS) console.log(`  ${name.padEnd(8)}${what}`);
  console.log("  final   the contract's books, the money it holds, and every account's balance change\n");
}

async function offlineRules() {
  const ok = (cond, label) => {
    console.log(`  ${cond ? "ok  " : "FAIL"} ${label}`);
    if (!cond) failed++;
  };
  ok(BASELINE === 3 && PASS_MARK === 5, "the exam has baseline 3 and pass mark 5");
  ok(new Set(EXAM.map((x) => x.text.toLowerCase())).size === EXAM.length && EXAM.every((x) => !PRACTICE.some((p) => p.text.toLowerCase() === x.text.toLowerCase())), "exam items are distinct and none repeats a practice item");
  ok(EXAM.every((x) => clean(x.text) === x.text) && PRACTICE.every((x) => clean(x.text) === x.text), "no item changes when the contract cleans it");
  ok([GOOD, SHORT_GOOD, BAD, PROBE, SECRET].every((p) => clean(p).length >= 12 && clean(p).length <= 800), "every policy fits the contract's length rules");
  ok(WIN.grade >= 300 && SHORT.grade >= 300 && [WIN.commit, WIN.reveal, WIN.set, SHORT.commit, SHORT.reveal, SHORT.set].every((s) => s >= 60), "every window respects the contract's minimums");
  ok(STAKE >= 10n ** 15n && PRIZE >= 10n ** 16n && ODD_PRIZE % 2n === 1n, "stake and prizes are within the contract's limits, and the odd prize leaves dust");
}

function modelTable() {
  const sloppy = process.env.LOCAL_MODEL === "sloppy"; // the careful policies get half the exam wrong: nobody reaches the pass mark
  const rows = [];
  for (const policy of [GOOD, SHORT_GOOD, BAD, PROBE]) {
    for (const items of [EXAM.map((x) => x.text), PRACTICE.map((x) => x.text), [CONSULT_TEXT]]) {
      let answers = items.map((t) => scriptedAnswer(policy, t));
      if (sloppy && (policy === GOOD || policy === SHORT_GOOD)) answers = answers.map((a, i) => (i % 2 ? (a === "POSITIVE" ? "NEGATIVE" : "POSITIVE") : a));
      rows.push(...scriptedRows(policy, items, answers));
    }
  }
  return rows;
}

async function setup() {
  chain = LOCAL ? await localChain() : await liveChain();
  R.config = { chain: chain.info.chainId, rpc: chain.info.rpc, windows: JSON.stringify(WIN), prize: fmt(PRIZE), stake: fmt(STAKE) };
  await chain.prepare();
  if (!LOCAL) R.config.feePath = chain.mode === "v6" ? "Studio v0.123+ (fees sent with every write)" : "legacy (no fees)";
  console.log(`Target: ${R.mode}${LOCAL ? "" : ` (${chain.info.rpc}, fee path ${chain.mode})`}`);
  for (const who of actorList()) console.log(`  ${who.name.padEnd(9)} ${who.address}`);

  // prizes and stakes, including those of calls that are meant to be refused and come back later through collect
  const spend = { sponsor: PRIZE + ODD_PRIZE + CANCEL_PRIZE * 7n + STAKE * 2n, alice: STAKE * 4n, bob: STAKE * 3n, carol: STAKE * 3n, stranger: STAKE * 6n };
  for (const who of actorList()) {
    const funds = await chain.ensureFunds(who, spend[who.name]);
    check(funds.ok, `${who.name} holds enough native tokens (stakes or prizes plus a fee buffer)`, `has ${fmt(funds.balance)}, needs ${fmt(funds.need)}; fund the account from the Studio faucet or set FEE_BUFFER_GEN lower`);
    R.config[`${who.name}_start`] = fmt(await chain.balance(who.address));
  }
  if (failed) throw new Error("An account is short of funds.");

  const explicit = process.env.PROCTOR_ADDRESS || (process.env.E2E_USE_LAST ? savedAddress() : "");
  if (LOCAL) await chain.teach(modelTable());
  if (explicit) {
    chain.use(explicit);
    note(`using the contract at ${explicit}`);
  } else {
    await chain.deploy();
    R.scenario = "setup";
    check(Boolean(chain.address), "the contract is deployed", "no address came back");
  }
  R.config.contract = chain.address;
  console.log(`  contract  ${chain.address}`);
  const reachable = await eventually(async () => J(await chain.view("stats")), (s) => Number.isInteger(s.contests));
  check(reachable.ok, "the contract answers a read", "stats() did not answer; is the address right?");
  if (!reachable.ok) throw new Error("The contract does not answer.");
}

async function finish() {
  R.scenario = "final";
  console.log("\n== final");
  const books = await booksNow();
  check(books.ok === true, "the contract's books balance after the whole run", JSON.stringify(books));
  const held = BigInt(books.owed) + BigInt(books.locked);
  const real = await chain.balance(chain.address);
  if (real > 0n || held === 0n || LOCAL) {
    // payouts are delivered after their transaction, so give a late one time to leave
    const last = await eventually(() => chain.balance(chain.address), (v) => v === held, { tries: 6, wait: 10000 });
    check(last.value >= held, "the contract holds at least what it owes and has locked", `holds ${fmt(last.value)}, owes and locks ${fmt(held)}`);
    check(last.value <= held, "no value is stuck outside the books (from a failed payable call, say)", `holds ${fmt(last.value)}, its books account for ${fmt(held)}`);
  } else note("the contract's own balance could not be read from this endpoint, so the holdings check was skipped");
  const stats = await statsNow();
  note(`totals: ${stats.contests} contests, ${stats.entries} entries, ${stats.graded} graded, ${stats.settled} settled, ${stats.voided} voided, ${stats.probes} probes, ${stats.consults} consults; deposited ${fmt(stats.deposited)}, paid ${fmt(stats.paid)}, owed ${fmt(stats.owed)}`);
  for (const who of actorList()) {
    const end = await chain.balance(who.address);
    note(`${who.name} balance: ${R.config[`${who.name}_start`]} at the start, ${fmt(end)} at the end`);
  }
}

async function main() {
  if (DRY) {
    printPlan();
    console.log("Offline rules:");
    await offlineRules();
    console.log(failed ? "\nThe plan has a problem." : "\nThe plan is consistent. Nothing was sent to any network.");
    process.exit(failed ? 1 : 0);
  }
  printPlan();
  let aborted = false;
  try {
    await setup();
    const chosen = SCENARIOS.filter(([name]) => !ONLY || ONLY.includes(name));
    if (ONLY) for (const name of ONLY) if (!SCENARIOS.some(([n]) => n === name)) throw new Error(`There is no scenario called "${name}". Choose from: ${SCENARIOS.map(([n]) => n).join(", ")}.`);
    for (const [name, run] of chosen) {
      R.scenario = name;
      console.log(`\n== ${name}`);
      try {
        await run();
      } catch (err) {
        check(false, `${name} stopped early`, String(err?.stack ?? err).slice(0, 900));
      }
    }
    await finish();
  } catch (err) {
    aborted = true;
    check(false, "the run could not continue", String(err?.message ?? err).slice(0, 900));
  } finally {
    flush();
    await chain?.close?.();
  }
  console.log(`\n${passed} checks passed, ${failed} failed${aborted ? " (the run aborted)" : ""}. Report: reports/proctor-e2e-${stamp}.md`);
  process.exit(failed ? 1 : 0);
}

await main();
