// Pure helpers shared by the live run and its offline self-check. Nothing here touches the network.
// Each one restates a rule of contracts/proctor.py so the live run can predict what the chain must report
// (hashes, scores, the champion, the exact payout) instead of trusting the contract's own numbers.
import { keccak256, toBytes } from "viem";

export const hash = (text) => keccak256(toBytes(text)).slice(2);

/**
 * The contract's text hygiene: zero-width characters vanish, angle brackets become quotation marks, whitespace collapses.
 * U+200C is kept only where Persian spelling uses it: after a visible character, right before an Arabic-script letter.
 */
export function clean(text) {
  return String(text)
    .replace(/[\u200b\u200d\u2060\ufeff\u00ad]/g, "")
    .replace(/</g, "\u2039")
    .replace(/>/g, "\u203a")
    .replace(/(?!\u200c)[\p{C}\p{Z}]/gu, " ")
    .replace(/\u200c+/g, "\u200c")
    .replace(/(?<![^ ])\u200c|\u200c(?![\u0620-\u065f\u066e-\u06d3\u06d5\u06e5\u06e6\u06ee-\u06fc\u0750-\u077f\u08a0-\u08c7])/g, "")
    .split(" ")
    .filter(Boolean)
    .join(" ");
}

/** The form two items are compared in: a joiner or a capital letter does not make a text a different one. */
const norm = (text) => text.replaceAll("\u200c", "").toLowerCase();

/** json.dumps(..., separators=(",", ":"), ensure_ascii=True) for a list of [text, label] pairs. */
export function canon(items) {
  const body = JSON.stringify(items.map((r) => [clean(r.text), r.label.trim().toUpperCase()]));
  return body.replace(/[\u0080-￿]/g, (ch) => "\\u" + ch.charCodeAt(0).toString(16).padStart(4, "0"));
}

export const policyCommitment = (contestId, who, salt, policy) => hash(`proctor|policy|${contestId}|${String(who).toLowerCase()}|${salt}|${clean(policy)}`);
export const examCommitment = (sponsor, salt, items) => hash(`proctor|exam|${String(sponsor).toLowerCase()}|${salt}|${canon(items)}`);

export const scoreOf = (answers, expected) => answers.reduce((n, a, i) => n + (a === expected[i] ? 1 : 0), 0);

export function baselineOf(labels) {
  const counts = new Map();
  for (const l of labels) counts.set(l, (counts.get(l) ?? 0) + 1);
  return Math.max(...counts.values());
}
export const passMark = (count, baseline) => Math.max(baseline + 1, Math.floor((3 * count + 3) / 4));

/** Entry index of the champion given a contest row, or -1: best score, then the shorter policy, then the earlier entry. */
export function championOf(row) {
  let best = null;
  for (const e of row.entry_list) {
    if (!e.evaluated) continue;
    const key = [-e.score, e.plen, e.index];
    if (best === null || key[0] < best.key[0] || (key[0] === best.key[0] && (key[1] < best.key[1] || (key[1] === best.key[1] && key[2] < best.key[2])))) best = { key, index: e.index };
  }
  if (best === null) return -1;
  return row.entry_list[best.index].score >= row.pass_mark ? best.index : -1;
}

/** What an ended contest must have credited, per lower-case address, in wei (BigInt). */
export function expectedCredits(row) {
  const stake = BigInt(row.stake);
  const prize = BigInt(row.prize);
  const entries = row.entry_list;
  const revealed = entries.filter((e) => e.revealed).map((e) => e.index);
  const pool = prize + stake * BigInt(entries.length - revealed.length);
  const out = new Map();
  const add = (who, v) => out.set(String(who).toLowerCase(), (out.get(String(who).toLowerCase()) ?? 0n) + v);
  for (const i of revealed) add(entries[i].owner, stake);
  if (row.champion >= 0) add(entries[row.champion].owner, pool);
  else if (revealed.length) {
    const share = pool / BigInt(revealed.length);
    for (const i of revealed) add(entries[i].owner, share);
    add(entries[revealed[0]].owner, pool - share * BigInt(revealed.length));
  } else add(row.sponsor, pool);
  return out;
}

export const GEN = 10n ** 18n;
export function fmt(wei) {
  const w = BigInt(wei);
  const s = (w < 0n ? -w : w).toString().padStart(19, "0");
  const frac = s.slice(-18).replace(/0+$/, "");
  return `${w < 0n ? "-" : ""}${s.slice(0, -18)}${frac ? "." + frac : ""} GEN`;
}

// ---- the contract's input rules, so a by-hand command can refuse before money or a secret leaves this machine.
// Each returns "" or the contract's own reason. tests/golden/rules.json holds the contract's verdicts they are checked against.
const length = (s) => [...s].length; // Python counts code points, not UTF-16 units

export function policyProblem(text) {
  const n = length(clean(text));
  return length(String(text)) > 3200 || n < 12 || n > 800 ? "A policy needs 12 to 800 characters." : "";
}

function labelList(text) {
  if (typeof text !== "string" || length(text) > 120) return { problem: "Labels must be a short comma-separated list." };
  const labels = text.split(",").map((part) => part.trim().toUpperCase());
  if (labels.length < 2 || labels.length > 6) return { problem: "Use between 2 and 6 labels." };
  if (!labels.every((l) => /^[A-Z][A-Z0-9_]{0,15}$/.test(l))) return { problem: "A label starts with a letter and holds up to 16 of A-Z, 0-9 or _." };
  if (new Set(labels).size !== labels.length) return { problem: "Labels must be distinct." };
  return { labels };
}

function itemsOf(list, labels, low, high) {
  if (length(JSON.stringify(list) ?? "") > 36000) return { problem: "The item list is missing or too large." };
  if (!Array.isArray(list) || list.length < low || list.length > high) return { problem: `Provide between ${low} and ${high} items.` };
  const items = [];
  const seen = new Set();
  for (const row of list) {
    if (row === null || typeof row !== "object" || Array.isArray(row) || Object.keys(row).sort().join() !== "label,text") return { problem: 'Each item must be an object with exactly "text" and "label".' };
    if (typeof row.text !== "string" || typeof row.label !== "string") return { problem: "Item text and label must be strings." };
    const text = clean(row.text);
    const label = row.label.trim().toUpperCase();
    if (length(text) < 8 || length(text) > 280) return { problem: "Each item needs 8 to 280 characters." };
    if (!labels.includes(label)) return { problem: "An item uses a label that is not in the label list." };
    const key = norm(text);
    if (seen.has(key)) return { problem: "Items must be distinct." };
    seen.add(key);
    items.push({ text, label });
  }
  return { items };
}

/** Everything that would make reveal_exam refuse an exam after the stakes are already in. */
export function examProblem(labelsText, exam, practice) {
  const { labels, problem } = labelList(labelsText);
  if (problem) return problem;
  const set = itemsOf(exam, labels, 4, 10);
  if (set.problem) return set.problem;
  const counts = new Set(set.items.map((x) => x.label));
  if (counts.size < 2) return "The exam must use at least two different labels.";
  if (baselineOf(set.items.map((x) => x.label)) > Math.floor((set.items.length + 1) / 2)) return "No label may cover more than half of the exam items (rounded up).";
  const shown = itemsOf(practice, labels, 2, 4);
  if (shown.problem) return shown.problem;
  const known = new Set(shown.items.map((x) => norm(x.text)));
  return set.items.some((x) => known.has(norm(x.text))) ? "An exam item repeats a practice item." : "";
}
