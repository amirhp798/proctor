// Hands-on command line for a deployed Proctor contract on Studionet.
// It keeps the salts and texts you will need to reveal later in .play-secrets.json (never commit that file). Entries are
// only ever added, and found again by their commitment, so trying something twice cannot destroy an earlier salt.
//
//   node scripts/play.mjs help
//
// Accounts come from SPONSOR_KEY, ALICE_KEY, BOB_KEY, CAROL_KEY, STRANGER_KEY (.env or the shell). `--as <name>` picks the sender.
import "./common.mjs";
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { randomBytes } from "node:crypto";
import { fileURLToPath } from "node:url";
import { parseGen, savedAddress } from "./common.mjs";
import { ACTOR_NAMES, liveChain, localChain } from "./driver.mjs";
import { baselineOf, clean, examCommitment, examProblem, fmt, passMark, policyCommitment, policyProblem } from "./lib.mjs";
import { scriptedRows } from "./scripted-model.mjs";

const HELP = `Proctor, by hand

  deploy                                   deploy the contract (as sponsor) and remember its address
  sample                                   write sample-exam.json and sample-practice.json to start from
  open --exam F --practice F [options]     open a contest as the sponsor and seal the exam in it
        --title T --brief B --labels A,B --prize 0.05 --stake 0.01 --max 4
        --commit 600 --reveal 600 --set 600 --grade 900      (window lengths in seconds)
  seal <id> "<policy>" [--as alice]        seal a policy (pays the stake); the salt is kept in .play-secrets.json
  reveal <id> [--as alice]                 reveal the policy you sealed
  open-exam <id>                           the sponsor reveals the exam kept in .play-secrets.json
  grade <id> <entry> [--as stranger]       the model runs the entry's policy on the exam (anyone may call)
  settle <id> [--as stranger]              end the contest and credit the money
  collect [--as alice]                     withdraw what the contract owes you
  cancel <id>                              the sponsor cancels a contest nobody entered
  probe <id> "<policy>" [--as stranger]    run any policy on the public practice items
  consult <id> "<text>" [--as stranger]    ask the champion's policy to label a text
  show <id> | list | stats | books | credit <name|address>
  wait <seconds>                           sleep (useful inside a script file)

Options: --as <${ACTOR_NAMES.join("|")}>   (default: sponsor for deploy, open, open-exam and cancel; stranger for the rest)

Rehearse a whole sequence offline, against the contract in direct mode (one command per line):
  node scripts/play.mjs --local-script steps.txt`;

class Refused extends Error {}
const refuse = (message) => {
  throw new Refused(message);
};

function parse(tokens) {
  const flags = {};
  const rest = [];
  for (let i = 0; i < tokens.length; i++) {
    if (tokens[i].startsWith("--")) flags[tokens[i].slice(2)] = tokens[i + 1] && !tokens[i + 1].startsWith("--") ? tokens[++i] : "true";
    else rest.push(tokens[i]);
  }
  const [command, ...args] = rest;
  return { command, args, flags };
}
const split = (line) => [...line.matchAll(/"([^"]*)"|(\S+)/g)].map((m) => m[1] ?? m[2]);

const SECRETS = process.env.PLAY_SECRETS || fileURLToPath(new URL("../.play-secrets.json", import.meta.url));
/** { exams: [...], policies: [...] }. A file written by an earlier version (objects keyed by contest) is read too. */
function loadSecrets() {
  if (!existsSync(SECRETS)) return { exams: [], policies: [] };
  const data = JSON.parse(readFileSync(SECRETS, "utf8"));
  if (!Array.isArray(data.exams)) data.exams = Object.values(data.exams ?? {}).map((x) => ({ ...x, commitment: examCommitment(x.sponsor, x.salt, x.items) }));
  if (!Array.isArray(data.policies)) {
    data.policies = Object.entries(data.policies ?? {}).map(([key, x]) => {
      const [contest, who] = key.split("|");
      return { ...x, commitment: policyCommitment(contest, who, x.salt, x.policy) };
    });
  }
  return data;
}
/** Read, add and replace the file in one go (no await in between), through a temporary file so it is never half written. */
function keep(kind, entry) {
  const data = loadSecrets();
  data[kind].push(entry);
  writeFileSync(`${SECRETS}.tmp`, JSON.stringify(data, null, 2) + "\n", { mode: 0o600 });
  renameSync(`${SECRETS}.tmp`, SECRETS);
}
const kept = (kind, commitment) => loadSecrets()[kind].find((x) => x.commitment === commitment);
// A window edge is only trusted this long after the clock says it passed.
const EDGE_SECONDS = 5;

const J = (s) => JSON.parse(s);
const salt = (tag) => `${tag}-${randomBytes(9).toString("hex")}`;
const readJson = (file) => {
  if (!file || !existsSync(file)) refuse(`Give an existing JSON file (got ${file}).`);
  return JSON.parse(readFileSync(file, "utf8"));
};
const DEFAULT_SENDER = { deploy: "sponsor", open: "sponsor", "open-exam": "sponsor", cancel: "sponsor" };
const senderOf = (command, flags) => {
  const name = flags.as ?? DEFAULT_SENDER[command] ?? "stranger";
  if (!ACTOR_NAMES.includes(name)) refuse(`--as must be one of ${ACTOR_NAMES.join(", ")}.`);
  return name;
};

function writeSamples() {
  const exam = [
    { text: "An absolute delight from the first scene to the last.", label: "POSITIVE" },
    { text: "The plot collapses and the acting is painfully wooden.", label: "NEGATIVE" },
    { text: "Warm, funny and beautifully shot; I want to see it again.", label: "POSITIVE" },
    { text: "I walked out halfway through, bored and annoyed.", label: "NEGATIVE" },
    { text: "A moving story with a superb cast and a perfect ending.", label: "POSITIVE" },
    { text: "Lazy writing, flat jokes, and a finale that makes no sense.", label: "NEGATIVE" },
  ];
  const practice = [
    { text: "I loved every minute of this wonderful film.", label: "POSITIVE" },
    { text: "A dull, tedious mess that wasted my evening.", label: "NEGATIVE" },
  ];
  writeFileSync("sample-exam.json", JSON.stringify(exam, null, 2) + "\n");
  writeFileSync("sample-practice.json", JSON.stringify(practice, null, 2) + "\n");
  console.log("Wrote sample-exam.json and sample-practice.json.");
}

const report = (r, label) => {
  console.log(`${label}: ${r.out.status}${r.hash ? `  tx ${r.hash}` : ""}  (${r.seconds}s)`);
  if (!r.out.ok) {
    console.log(`  ${r.out.detail ?? r.error ?? "see the transaction in the Studio explorer"}`);
    process.exitCode = 1;
  }
  return r;
};

function showContest(row) {
  console.log(`contest ${row.id}: ${row.title}\n  ${row.brief}`);
  console.log(`  status ${row.status}, phase ${row.phase}, sponsor ${row.sponsor}`);
  console.log(`  prize ${fmt(row.prize)}, stake ${fmt(row.stake)}, holds ${fmt(row.held)}, labels ${row.labels.join("/")}`);
  console.log(`  entries ${row.entries} (revealed ${row.revealed}, graded ${row.evaluated}), exam ${row.cases.length ? `open, baseline ${row.baseline}, pass mark ${row.pass_mark}` : "sealed"}`);
  for (const e of row.entry_list) console.log(`  #${e.index} ${e.owner} ${e.revealed ? `revealed ${JSON.stringify(e.policy)}` : "sealed"}${e.evaluated ? `, score ${e.score}, answers ${e.answers.join(",")}` : ""}`);
  console.log(`  champion ${row.champion >= 0 ? `#${row.champion}` : "none"}${row.ended_note ? `; ${row.ended_note}` : ""}`);
}

/** Runs one command on a chain whose contract address is already set. */
async function execute(chain, { command, args, flags }) {
  const asName = senderOf(command, flags);
  const who = chain.actors[asName];
  if (!who) refuse(`${asName.toUpperCase()}_KEY is not set.`);
  const idArg = () => {
    if (!/^\d+$/.test(args[0] ?? "")) refuse("Give the contest id first.");
    return BigInt(args[0]);
  };
  const row = async (id) => J(await chain.view("get_contest", [id]));
  const entryOf = async (id) => J(await chain.view("entry_of", [id, who.address]));
  const refusals = async () => J(await chain.view("refusal_of", [who.address]));
  // The contract refuses a call that carries money without failing the transaction (a failed one would keep the money),
  // so "the transaction went through" is not yet "the contract accepted it".
  const pay = async (fn, args, value) => {
    const before = (await refusals()).count;
    if (!report(await chain.send(who, fn, args, { value }), fn).out.ok) return false;
    const after = await refusals();
    if (after.count === before) return true;
    console.log(`  refused: ${after.reason}\n  Your ${fmt(value)} is credited to you; take it back with: collect --as ${asName}`);
    process.exitCode = 1;
    return false;
  };
  const nonAscii = (text) => /[^\x00-\x7f]/.test(text);

  // offline rehearsal only: tell the scripted model what this call is about to ask it
  if (chain.kind === "local" && ["grade", "probe", "consult"].includes(command)) {
    const r = await row(idArg());
    const [policy, items] =
      command === "grade" ? [r.entry_list[Number(args[1])]?.policy, r.cases.map((c) => c.text)]
      : command === "probe" ? [args[1], r.practice.map((c) => c.text)]
      : [r.champion >= 0 ? r.entry_list[r.champion].policy : undefined, [args[1]]];
    if (policy && items[0]) await chain.teach(scriptedRows(policy, items));
  }

  switch (command) {
    case "sample":
      writeSamples();
      return;
    case "deploy":
      await chain.deploy();
      console.log(`Deployed at ${chain.address}${chain.kind === "live" ? " (saved in .proctor-address)" : ""}.`);
      return;
    case "wait":
      await chain.pause(Number(args[0] ?? 0) * 1000);
      return;
    case "open": {
      const exam = readJson(flags.exam);
      const practice = readJson(flags.practice);
      const labels = flags.labels ?? "POSITIVE,NEGATIVE";
      // a sealed exam that reveal_exam would refuse costs the whole prize, so it is checked before anything is sent
      const problem = examProblem(labels, exam, practice);
      if (problem) refuse(`This contest could never be graded: ${problem}`);
      const examSalt = salt("exam");
      const commitment = examCommitment(who.address, examSalt, exam);
      // very new characters can be read differently by the contract's Python; let the contract confirm the hash
      if (nonAscii(JSON.stringify(exam)) && (await chain.view("set_commitment_of", [who.address, labels, JSON.stringify(exam), examSalt])) !== commitment) {
        refuse("The contract reads a character in this exam differently (a very new emoji or symbol?). Remove it and try again.");
      }
      const baseline = baselineOf(exam.map((x) => x.label.trim().toUpperCase()));
      console.log(`Exam of ${exam.length} items: baseline ${baseline}, pass mark ${passMark(exam.length, baseline)}.`);
      keep("exams", { commitment, salt: examSalt, items: exam, labels, sponsor: who.address }); // before sending
      const args = [
        flags.title ?? "Prompt contest",
        flags.brief ?? "Write a policy the model can follow to label the hidden exam items correctly.",
        labels,
        JSON.stringify(practice),
        commitment,
        BigInt(exam.length),
        parseGen(flags.stake ?? "0.01"),
        BigInt(flags.max ?? 4),
        BigInt(flags.commit ?? 600),
        BigInt(flags.reveal ?? 600),
        BigInt(flags.set ?? 600),
        BigInt(flags.grade ?? 900),
      ];
      if (await pay("open_contest", args, parseGen(flags.prize ?? "0.05"))) {
        const ids = J(await chain.view("contests_of", [who.address]));
        let id = ids[ids.length - 1];
        for (const candidate of [...ids].reverse()) {
          if ((await row(BigInt(candidate))).set_commit === commitment) {
            id = candidate;
            break;
          }
        }
        console.log(`Contest ${id} is open. The exam and its salt are kept in ${SECRETS} until you run: open-exam ${id}`);
      }
      return;
    }
    case "seal": {
      const id = idArg();
      const text = args[1];
      if (!text) refuse('Give the policy text: seal <id> "<policy>".');
      // the hash hides the policy, so a wrong length would only surface at reveal time, with the stake already paid
      const problem = policyProblem(text);
      if (problem) refuse(problem);
      const contest = await row(id);
      if (contest.status !== "OPEN" || chain.now() >= contest.commit_end) refuse("The commit window is closed.");
      if (contest.sponsor.toLowerCase() === who.address.toLowerCase()) refuse("The sponsor cannot enter its own contest.");
      if (await entryOf(id)) refuse("You already entered this contest; a sealed policy cannot be changed.");
      if (contest.entries >= contest.max_entries) refuse("The contest is full.");
      const s = salt("policy");
      const commitment = policyCommitment(id, who.address, s, text);
      if (nonAscii(text) && (await chain.view("commitment_of", [id, who.address, text, s])) !== commitment) {
        refuse("The contract reads a character in this policy differently (a very new emoji or symbol?). Remove it and try again.");
      }
      keep("policies", { commitment, salt: s, policy: text }); // before sending, so a salt is never lost
      if (await pay("commit", [id, commitment], BigInt(contest.stake))) console.log(`Sealed ${[...clean(text)].length} characters. Reveal later with: reveal ${id} --as ${asName}`);
      return;
    }
    case "reveal": {
      const id = idArg();
      const contest = await row(id);
      // even a refused transaction publishes its arguments: never send a policy while others can still enter
      if (chain.now() < contest.commit_end + EDGE_SECONDS) refuse(`The reveal window is not open yet (${Math.max(0, contest.commit_end - chain.now())}s of the commit window left). Sending now would publish your policy to people who can still copy it.`);
      if (contest.status !== "OPEN" || chain.now() >= contest.reveal_end) refuse("The reveal window is over.");
      const mine = await entryOf(id);
      if (!mine) refuse("You have no entry in this contest.");
      if (mine.revealed) refuse("You already revealed.");
      const secret = kept("policies", mine.commitment);
      if (!secret) refuse(`No kept policy matches your commitment in that contest (looked in ${SECRETS}).`);
      report(await chain.send(who, "reveal", [id, secret.policy, secret.salt]), "reveal");
      return;
    }
    case "open-exam": {
      const id = idArg();
      const contest = await row(id);
      // the same rule: an exam sent too early is public while policies can still be written for it
      if (contest.sponsor.toLowerCase() !== who.address.toLowerCase()) refuse("Only the sponsor can open the exam.");
      if (chain.now() < contest.reveal_end + EDGE_SECONDS) refuse(`The reveal window has not ended (${Math.max(0, contest.reveal_end - chain.now())}s left). Sending the exam now would publish it too early.`);
      if (contest.status !== "OPEN" || chain.now() >= contest.set_end) refuse("The exam window is over.");
      if (contest.revealed === 0) refuse("Nobody revealed a policy; let the contest lapse.");
      const secret = kept("exams", contest.set_commit);
      if (!secret) refuse(`No kept exam matches that contest (looked in ${SECRETS}).`);
      report(await chain.send(who, "reveal_exam", [id, JSON.stringify(secret.items), secret.salt]), "reveal_exam");
      return;
    }
    case "grade":
      if (!/^\d+$/.test(args[1] ?? "")) refuse("Give the entry number: grade <id> <entry>.");
      report(await chain.send(who, "evaluate", [idArg(), BigInt(args[1])]), "evaluate");
      return;
    case "settle":
      report(await chain.send(who, "settle", [idArg()]), "settle");
      return;
    case "cancel":
      report(await chain.send(who, "cancel", [idArg()]), "cancel");
      return;
    case "collect": {
      const owed = BigInt(await chain.view("credit_of", [who.address]));
      console.log(`${asName} is owed ${fmt(owed)}.`);
      if (owed > 0n) report(await chain.send(who, "collect", [], { kind: "message" }), "collect");
      return;
    }
    case "probe": {
      const id = idArg();
      if (!report(await chain.send(who, "probe", [id, args[1] ?? ""]), "probe").out.ok) return;
      const last = (await row(id)).probe_log.findLast((t) => t.by.toLowerCase() === who.address.toLowerCase());
      if (last) console.log(`your probe: score ${last.score}, answers ${last.answers.join(",")} (${JSON.stringify(last.text)})`);
      return;
    }
    case "consult": {
      const id = idArg();
      if (!report(await chain.send(who, "consult", [id, args[1] ?? ""]), "consult").out.ok) return;
      const last = (await row(id)).consult_log.findLast((t) => t.by.toLowerCase() === who.address.toLowerCase());
      if (last) console.log(`the champion's policy answered ${last.answers[0]} for ${JSON.stringify(last.text)}`);
      return;
    }
    case "show":
      showContest(await row(idArg()));
      return;
    case "list": {
      const out = J(await chain.view("list_contests", [0n, 20n]));
      console.log(`${out.total} contests`);
      for (const c of out.contests) console.log(`  #${c.id} ${c.status} ${c.phase} "${c.title}" prize ${fmt(c.prize)} entries ${c.entries}`);
      return;
    }
    case "stats":
      console.log(J(await chain.view("stats")));
      return;
    case "books":
      console.log(J(await chain.view("solvency")));
      return;
    case "credit": {
      const target = args[0] ?? asName;
      console.log(fmt(BigInt(await chain.view("credit_of", [chain.actors[target]?.address ?? target]))));
      return;
    }
    default:
      refuse(`Unknown command "${command}". Run: node scripts/play.mjs help`);
  }
}

async function main() {
  const argv = process.argv.slice(2);
  if (argv[0] === "--local-script") {
    if (!argv[1] || !existsSync(argv[1])) refuse("Give the script file: --local-script steps.txt");
    const chain = await localChain();
    try {
      await chain.prepare();
      for (const raw of readFileSync(argv[1], "utf8").split(/\r?\n/)) {
        const line = raw.trim();
        if (!line || line.startsWith("#")) continue;
        console.log(`\n> ${line}`);
        try {
          await execute(chain, parse(split(line)));
        } catch (err) {
          if (!(err instanceof Refused)) throw err;
          console.log(`  ${err.message}`);
          process.exitCode = 1;
        }
      }
    } finally {
      await chain.close();
    }
    return;
  }
  const parsed = parse(argv);
  if (!parsed.command || parsed.command === "help" || parsed.flags.help) {
    console.log(HELP);
    return;
  }
  if (parsed.command === "sample") return writeSamples();
  const asName = senderOf(parsed.command, parsed.flags);
  const chain = await liveChain({ need: [asName] });
  await chain.prepare();
  if (parsed.command !== "deploy") {
    const address = process.env.PROCTOR_ADDRESS || savedAddress();
    if (!address) refuse("No contract address. Run `node scripts/play.mjs deploy`, or set PROCTOR_ADDRESS.");
    chain.use(address);
  }
  await execute(chain, parsed);
}

try {
  await main();
} catch (err) {
  console.error(String(err?.message ?? err));
  process.exit(1);
}
process.exit(process.exitCode ?? 0);
