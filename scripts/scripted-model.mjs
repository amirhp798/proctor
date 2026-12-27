// A scripted stand-in for the model, used only by the offline rehearsals (--local): it labels reviews by a small word list,
// or answers a constant when the policy says so. It says nothing about how the real model behaves.
import { clean } from "./lib.mjs";

const POSITIVE_WORDS = ["delight", "loved", "wonderful", "warm", "funny", "beautifully", "moving", "superb", "perfect", "heartwarming", "smiled"];
const NEGATIVE_WORDS = ["dull", "tedious", "wasted", "collapses", "wooden", "bored", "annoyed", "lazy", "flat", "no sense", "mess"];

export function scriptedAnswer(policy, text) {
  if (/always answer positive/i.test(policy)) return "POSITIVE";
  const t = text.toLowerCase();
  const pos = POSITIVE_WORDS.filter((w) => t.includes(w)).length;
  const neg = NEGATIVE_WORDS.filter((w) => t.includes(w)).length;
  return neg > pos ? "NEGATIVE" : "POSITIVE";
}

/** Rows for the bridge, one per item since the contract makes one model call per item: the prompt's end and the label. */
export function scriptedRows(policy, items, answers = items.map((t) => scriptedAnswer(policy, t))) {
  return items.map((text, i) => ({ prefix: `<policy>${clean(policy)}</policy>\n<item>${clean(text)}</item>`, label: answers[i] }));
}
