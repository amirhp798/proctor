// Studio v0.123 (Consensus v0.6) refuses every deploy and write that comes without protocol fees
// (FeeValueMustBeNonZero / FeesDistributionMissing). This file finds out which fee path the endpoint wants and builds the
// `fees` argument for genlayer-js >= 2.0.
//   sim_getFeeConfig answers with a result   -> v0.123 or later: fees are required
//   JSON-RPC error -32601 (method not found) -> legacy Studio: send no fees
//   network / HTTP trouble                   -> unknown: retry, never treat it as legacy
// Per consensus round; what is not used is refunded. In the Studio sources this budget pays for storage and receipt bytes,
// not for model calls, so the number of exam items hardly moves it. Time is limited separately (600 s per node by default
// there; the public server's setting is not known). Raise this only if a call reports that it ran out of budget.
const EXECUTION_BUDGET = 100000000000000000n;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function feeMode(rpcUrl, { tries = 5 } = {}) {
  let lastError = "";
  for (let i = 0; i < tries; i++) {
    try {
      const res = await fetch(rpcUrl, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "sim_getFeeConfig", params: [] }) });
      const body = await res.json();
      if (body?.error) {
        if (body.error.code === -32601) return "legacy";
        lastError = `${body.error.code}: ${body.error.message}`;
      } else if (body && "result" in body) return "v6";
    } catch (err) {
      lastError = String(err?.message ?? err);
    }
    await sleep(3000 * (i + 1));
  }
  throw new Error(`Could not tell which fee path Studionet uses (${lastError}). Try again in a minute.`);
}

/** Fees for deploys and ordinary writes, including the ones that run the model (evaluate, probe, consult). */
export async function plainFees(client) {
  const est = await client.estimateTransactionFees({ executionBudgetPerRound: EXECUTION_BUDGET });
  return { distribution: est.distribution, feeValue: est.feeValue };
}

/** Fees for a call that sends money out (collect): the estimate must see the emitted transfer. Falls back to the plain estimate. */
export async function messageFees(client, call) {
  try {
    const est = await client.estimateTransactionFeesForWrite(call);
    return {
      distribution: est.distribution,
      ...(est.messageAllocations?.length ? { messageAllocations: est.messageAllocations } : {}),
      feeValue: est.feeValue,
    };
  } catch {
    return plainFees(client);
  }
}

/** `kind` is "plain" or "message". Returns {} on a legacy endpoint, so it can always be spread into the call. */
export async function feesArg(client, mode, kind, call) {
  if (mode !== "v6") return {};
  return { fees: kind === "message" ? await messageFees(client, call) : await plainFees(client) };
}
