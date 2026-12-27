// Small helpers shared by the live scripts: GEN amounts, raw JSON-RPC, balances, funding and the chain clock.
// Importing this file also installs the request pacing from net.mjs.
import "./env.mjs"; // first: the settings must be in place before the pacing module reads them
import "./net.mjs";
import { existsSync, readFileSync } from "node:fs";
export { loadEnv } from "./env.mjs";
import { studionet } from "genlayer-js/chains";

export const RPC_URL = studionet.rpcUrls.default.http[0];

/** "0.05" -> 50000000000000000n, without going through floating point. */
export function parseGen(text) {
  const m = /^(\d+)(?:\.(\d{1,18}))?$/.exec(String(text).trim());
  if (!m) throw new Error(`"${text}" is not an amount of GEN (use digits and an optional decimal part, e.g. 0.05).`);
  return BigInt(m[1]) * 10n ** 18n + BigInt((m[2] ?? "").padEnd(18, "0"));
}

export function savedAddress() {
  const file = new URL("../.proctor-address", import.meta.url);
  return existsSync(file) ? readFileSync(file, "utf8").trim() : "";
}

/** One JSON-RPC call. Returns {result, error, date} and never throws on a JSON-RPC error. BigInt params are sent as bare numbers. */
export async function rpc(method, params = []) {
  const body = `{"jsonrpc":"2.0","id":1,"method":${JSON.stringify(method)},"params":${JSON.stringify(params, (_k, v) => (typeof v === "bigint" ? `__BIG__${v}__` : v)).replace(/"__BIG__(\d+)__"/g, "$1")}}`;
  const res = await fetch(RPC_URL, { method: "POST", headers: { "content-type": "application/json" }, body });
  const out = await res.json();
  return { result: out.result, error: out.error, date: res.headers.get("date") };
}

export async function balanceOf(address) {
  const { result, error } = await rpc("eth_getBalance", [address, "latest"]);
  if (error) throw new Error(`eth_getBalance: ${error.message ?? JSON.stringify(error)}`);
  return BigInt(result);
}

/** Asks Studio's simulator to credit an account. Throws when the endpoint refuses. */
export async function fundAccount(address, wei) {
  const { error } = await rpc("sim_fundAccount", [address, BigInt(wei)]);
  if (error) throw new Error(error.message ?? JSON.stringify(error));
}

// The chain clock. The contract reads the network's time, so waits are planned against the server's clock, which is
// taken from the HTTP Date header (one-second resolution, so half a second is added back).
let skewMs = 0;
export async function syncClock() {
  const t0 = Date.now();
  const { date } = await rpc("eth_chainId");
  const t1 = Date.now();
  if (date && Number.isFinite(Date.parse(date))) skewMs = Date.parse(date) + 500 - Math.round((t0 + t1) / 2);
  return skewMs;
}
export const chainNow = () => Math.floor((Date.now() + skewMs) / 1000);
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
