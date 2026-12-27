// The two chains the end-to-end run can talk to, behind one interface:
//   live  - Studionet, through genlayer-js (fees, pacing and receipts as described in the README)
//   local - the contract itself, run in direct mode by tests/bridge/test_bridge.py, with a scripted model and a warped clock.
//           It cannot say anything about the network, but it lets the whole run (every expectation, every refusal, every
//           payout prediction) be rehearsed against the real contract code without a network.
//
// Interface (both): kind, actors{sponsor,alice,bob,carol,stranger}, address, info, deploy(), send(), view(), balance(), ensureFunds(),
//                   now(), waitUntil(ts), pause(ms), teach(table), close()
import "./common.mjs";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { writeFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { balanceOf, chainNow, fundAccount, parseGen, sleep, syncClock, RPC_URL } from "./common.mjs";
import { decide, outcome } from "./receipt.mjs";
import { feeMode, feesArg } from "./fees.mjs";
import { deploy as deployLive } from "./deploy.mjs";

export const ACTOR_NAMES = ["sponsor", "alice", "bob", "carol", "stranger"];
const feeBuffer = () => parseGen(process.env.FEE_BUFFER_GEN ?? "1"); // native tokens an account keeps on top of what it stakes

const keyOf = (name) => `${name.toUpperCase()}_KEY`;

/**
 * Sends a transaction, trying again only while it certainly never left. The SDK can throw after the node has already
 * accepted the signed transaction (it then waits for the receipt), and a second send would pay a prize or a stake
 * twice, so a resend needs the account's nonce to be where it was before the first attempt.
 */
export async function submitOnce(client, address, submit, { tries = 3, pause = sleep } = {}) {
  const nonce = async () => {
    try {
      return String(await client.getCurrentNonce({ address }));
    } catch {
      return null;
    }
  };
  const before = await nonce();
  let lastError;
  for (let attempt = 1; attempt <= tries; attempt++) {
    try {
      return await submit();
    } catch (err) {
      lastError = err;
    }
    if (attempt === tries) break;
    await pause(4000 * attempt);
    const now = await nonce();
    if (before === null || now !== before) {
      throw Object.assign(new Error(`The transaction may already have been sent, so it was not sent again. Check the contract before retrying. (${String(lastError?.shortMessage ?? lastError?.message ?? lastError).slice(0, 200)})`), { maybeSubmitted: true });
    }
  }
  throw lastError;
}

// ------------------------------------------------------------------------------------------------ live

export async function liveChain({ dryRun = false, need = ACTOR_NAMES } = {}) {
  const sdk = await import("genlayer-js");
  const { studionet } = await import("genlayer-js/chains");
  const actors = {};
  for (const name of ACTOR_NAMES) {
    const key = process.env[keyOf(name)];
    if (!/^0x[0-9a-fA-F]{64}$/.test(key ?? "")) {
      if (dryRun || !need.includes(name)) continue;
      throw new Error(`${keyOf(name)} is missing or is not a 0x... private key. Run "npm run keys" (it writes .env) or set the variable.`);
    }
    const account = sdk.createAccount(key);
    actors[name] = { name, account, client: sdk.createClient({ chain: studionet, account }), address: account.address, lower: account.address.toLowerCase() };
  }
  const viewer = Object.values(actors)[0];
  if (!viewer && !dryRun) throw new Error("No account key is set (SPONSOR_KEY, ALICE_KEY, ...). Run \"npm run keys\" or set the variables.");
  const chain = {
    kind: "live",
    actors,
    address: "",
    mode: "unknown",
    info: { rpc: RPC_URL, chainId: studionet.id },
    async prepare() {
      await syncClock();
      chain.mode = await feeMode(RPC_URL);
      chain.info.feeMode = chain.mode;
    },
    async deploy() {
      const { address } = await deployLive(process.env.SPONSOR_KEY);
      chain.address = address;
      writeFileSync(new URL("../.proctor-address", import.meta.url), address + "\n");
      return address;
    },
    use(address) {
      chain.address = address;
    },
    async send(who, fn, args, { value = 0n, kind = "plain", retries = Number(process.env.DECIDE_RETRIES ?? 400) } = {}) {
      const t0 = Date.now();
      const done = (extra) => ({ who, fn, seconds: Math.round((Date.now() - t0) / 1000), ...extra });
      let hash = null;
      try {
        const call = { account: who.account, address: chain.address, functionName: fn, args, value };
        const fees = await feesArg(who.client, chain.mode, kind, call);
        hash = await submitOnce(who.client, who.address, () => who.client.writeContract({ address: chain.address, functionName: fn, args, ...(value > 0n ? { value } : {}), ...fees }));
        const receipt = await decide(who.client, hash, { retries, interval: 3000 });
        return done({ hash, receipt, out: outcome(receipt), sent: true });
      } catch (err) {
        const message = String(err?.shortMessage ?? err?.message ?? err).slice(0, 500);
        const sent = Boolean(hash) || Boolean(err?.maybeSubmitted);
        const status = hash ? "submitted, not decided in time" : sent ? "possibly submitted, no transaction hash" : "not submitted";
        return done({ hash, receipt: null, out: { ok: false, known: false, status, detail: message }, sent, error: message });
      }
    },
    async view(fn, args = []) {
      let last;
      for (let attempt = 1; attempt <= 4; attempt++) {
        try {
          return await viewer.client.readContract({ address: chain.address, functionName: fn, args });
        } catch (err) {
          last = err;
          if (attempt < 4) await sleep(3000 * attempt);
        }
      }
      throw last;
    },
    async viewFails(fn, args = []) {
      try {
        await viewer.client.readContract({ address: chain.address, functionName: fn, args });
        return false;
      } catch {
        return true;
      }
    },
    balance: (address) => balanceOf(address),
    async ensureFunds(who, spend) {
      const need = spend + feeBuffer();
      let bal = await balanceOf(who.address);
      if (bal < need) {
        try {
          await fundAccount(who.address, need - bal + feeBuffer());
        } catch {
          /* the check below reports it */
        }
        bal = await balanceOf(who.address);
      }
      return { ok: bal >= need, balance: bal, need };
    },
    now: chainNow,
    async waitUntil(ts) {
      let guard = 0;
      while (chainNow() < ts) {
        const left = ts - chainNow();
        await sleep(Math.min(Math.max(left, 1), 30) * 1000);
        if (++guard % 20 === 0) await syncClock();
      }
    },
    pause: sleep,
    async teach() {},
    async close() {},
  };
  return chain;
}

// ------------------------------------------------------------------------------------------------ local

const wire = (v) => JSON.stringify(v, (_k, x) => (typeof x === "bigint" ? { $int: x.toString() } : x));

export async function localChain() {
  const sdk = await import("genlayer-js");
  const actors = {};
  for (const name of ACTOR_NAMES) {
    const account = sdk.createAccount("0x" + randomBytes(32).toString("hex"));
    actors[name] = { name, account, address: account.address, lower: account.address.toLowerCase() };
  }
  const root = fileURLToPath(new URL("..", import.meta.url));
  const child = spawn("python3", ["-m", "pytest", "tests/bridge/test_bridge.py", "-s", "-q", "-p", "no:cacheprovider", "--no-header"], {
    cwd: root,
    env: { ...process.env, PROCTOR_BRIDGE: "1" },
    stdio: ["ignore", "pipe", "pipe", "pipe"], // fd 3 carries the requests: the direct runner swaps fd 0 while it loads a contract
  });
  const pending = [];
  let ready;
  const readyPromise = new Promise((resolve, reject) => {
    ready = { resolve, reject };
  });
  let tail = "";
  createInterface({ input: child.stdout }).on("line", (line) => {
    if (!line.startsWith("@@")) {
      tail = (tail + "\n" + line).slice(-2000);
      return;
    }
    const msg = JSON.parse(line.slice(2));
    if (msg.ready) return ready.resolve();
    const waiter = pending.shift();
    if (waiter) waiter(msg);
  });
  child.stderr.on("data", (d) => (tail = (tail + "\n" + d).slice(-2000)));
  child.on("exit", (code) => {
    const err = new Error(`The local bridge stopped (exit ${code}). Last output:\n${tail}`);
    ready.reject(err);
    while (pending.length) pending.shift()({ ok: false, error: err.message, fatal: true });
  });
  const ask = (msg) =>
    new Promise((resolve, reject) => {
      pending.push((reply) => (reply.fatal ? reject(new Error(reply.error)) : resolve(reply)));
      child.stdio[3].write(wire(msg) + "\n");
    });
  await readyPromise;

  const chain = {
    kind: "local",
    actors,
    address: "local-contract",
    mode: "local",
    info: { rpc: "direct mode (tests/bridge)", chainId: "local" },
    async prepare() {
      for (const a of Object.values(actors)) await ask({ op: "fund", who: a.address, wei: parseGen("100").toString() });
    },
    async deploy() {
      return chain.address;
    },
    use() {},
    async send(who, fn, args, { value = 0n } = {}) {
      const reply = await ask({ op: "call", fn, args, sender: who.address, value: value.toString() });
      const receipt = {
        statusName: "ACCEPTED",
        consensus_data: { leader_receipt: [{ execution_result: reply.ok ? "SUCCESS" : "ERROR", result: { payload: { readable: reply.ok ? String(reply.result) : reply.error } } }] },
      };
      return { who, fn, hash: "0xlocal" + (reply.n ?? 0).toString(16).padStart(8, "0"), receipt, out: outcome(receipt), sent: true, seconds: 0, result: reply.result };
    },
    async view(fn, args = []) {
      const reply = await ask({ op: "call", fn, args, sender: actors.sponsor.address, value: "0" });
      if (!reply.ok) throw new Error(reply.error);
      return reply.result;
    },
    async viewFails(fn, args = []) {
      const reply = await ask({ op: "call", fn, args, sender: actors.sponsor.address, value: "0" });
      return !reply.ok;
    },
    async balance(address) {
      const reply = await ask({ op: "balance", who: address });
      return BigInt(reply.result);
    },
    async ensureFunds() {
      return { ok: true, balance: 0n, need: 0n };
    },
    now: () => localNow,
    async waitUntil(ts) {
      if (localNow < ts) await chain.pause((ts - localNow) * 1000);
    },
    async pause(ms) {
      const reply = await ask({ op: "warp", seconds: Math.ceil(ms / 1000) });
      localNow = reply.result;
    },
    async teach(table) {
      await ask({ op: "teach", table });
    },
    async close() {
      try {
        child.stdio[3].write(wire({ op: "quit" }) + "\n");
      } catch {
        /* already gone */
      }
      setTimeout(() => child.kill(), 15000).unref();
    },
  };
  let localNow = (await ask({ op: "now" })).result;
  const callOriginal = chain.send;
  chain.send = async (...a) => {
    const r = await callOriginal(...a);
    localNow = (await ask({ op: "now" })).result;
    return r;
  };
  return chain;
}

