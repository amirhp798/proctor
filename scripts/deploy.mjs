// Deploys contracts/proctor.py to Studionet and prints the address.
// Usage: DEPLOY_KEY=0x... node scripts/deploy.mjs      (the address is also written to .proctor-address)
import "./net.mjs";
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { outcome, decide } from "./receipt.mjs";
import { feeMode, feesArg } from "./fees.mjs";

export async function deploy(key = process.env.DEPLOY_KEY ?? process.env.SPONSOR_KEY) {
  if (!/^0x[0-9a-fA-F]{64}$/.test(key ?? "")) {
    throw new Error("Set DEPLOY_KEY (or SPONSOR_KEY) to the private key (0x...) of an account funded on Studionet.");
  }
  const sdk = await import("genlayer-js");
  const { studionet } = await import("genlayer-js/chains");
  const account = sdk.createAccount(key);
  const client = sdk.createClient({ chain: studionet, account });
  const code = new Uint8Array(readFileSync(new URL("../contracts/proctor.py", import.meta.url)));
  const mode = await feeMode(studionet.rpcUrls.default.http[0]);
  console.log(`Deploying from ${account.address} (fee path: ${mode}) ...`);
  const hash = await client.deployContract({ code, args: [], ...(await feesArg(client, mode, "plain")) });
  const receipt = await decide(client, hash, { retries: 200, interval: 3000 });
  const out = outcome(receipt);
  if (!out.known) console.log(`note: the receipt has no readable result (${out.status}); continuing to look for the contract address.`);
  // A deployment that finished with an error never has an address worth scraping.
  if (out.known && !out.ok) throw new Error(`Deployment was decided as ${out.status}`);
  const address = receipt?.txDataDecoded?.contractAddress ?? receipt?.data?.contract_address ?? receipt?.recipient ?? receipt?.to_address;
  if (!address) throw new Error(`Deployed, but the address is not in the receipt. Look up transaction ${hash} in the explorer.`);
  return { address, hash };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const { address, hash } = await deploy();
    writeFileSync(new URL("../.proctor-address", import.meta.url), address + "\n");
    console.log(`Contract: ${address}\nTransaction: ${hash}`);
  } catch (err) {
    console.error(String(err?.message ?? err));
    process.exit(1);
  }
}
