// Paces and retries every HTTP request of the process (the SDK's and ours), because Studionet allows about 60 requests
// a minute per IP address and answers 429 or a gateway error when a client is too eager.
//   - at least MIN_RPC_GAP_SECONDS (default 1.5, never below 1.5) between two requests
//   - 429, 502, 503, 504, timeouts and dropped connections are retried with a growing pause
// Import this file first; it replaces globalThis.fetch once.
const MIN_GAP_MS = Math.max(1500, Math.round(Number(process.env.MIN_RPC_GAP_SECONDS ?? 1.5) * 1000));
const MAX_TRIES = Number(process.env.RPC_MAX_TRIES ?? 7);
const RETRY_STATUS = new Set([429, 502, 503, 504]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

if (!globalThis.__proctorPaced) {
  globalThis.__proctorPaced = true;
  const realFetch = globalThis.fetch.bind(globalThis);
  let queue = Promise.resolve();
  let lastAt = 0;

  const once = async (input, init) => {
    const wait = lastAt + MIN_GAP_MS - Date.now();
    if (wait > 0) await sleep(wait);
    lastAt = Date.now();
    return realFetch(input, init);
  };

  const paced = async (input, init) => {
    let delay = 2000;
    for (let attempt = 1; ; attempt++) {
      try {
        const res = await once(input, init);
        if (!RETRY_STATUS.has(res.status) || attempt >= MAX_TRIES) return res;
        const asked = Number(res.headers.get("retry-after"));
        delay = Number.isFinite(asked) && asked > 0 ? Math.min(asked * 1000, 60000) : delay;
      } catch (err) {
        if (init?.signal?.aborted && attempt >= MAX_TRIES) throw err;
        if (attempt >= MAX_TRIES) throw err;
      }
      await sleep(delay + Math.floor(Math.random() * 500));
      delay = Math.min(delay * 2, 60000);
    }
  };

  globalThis.fetch = (input, init) => {
    const run = queue.then(() => paced(input, init));
    queue = run.catch(() => undefined);
    return run;
  };
}
export const MIN_GAP_SECONDS = MIN_GAP_MS / 1000;
