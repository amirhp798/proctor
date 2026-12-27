// Loads .env into process.env (without overriding what the shell or a Codespaces secret already set).
// It has no imports on purpose: modules that read settings when they are loaded (the request pacing) must run after it.
import { existsSync, readFileSync } from "node:fs";

export function loadEnv() {
  const url = new URL("../.env", import.meta.url);
  if (!existsSync(url)) return;
  for (const raw of readFileSync(url, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const m = /^([A-Za-z0-9_]+)\s*=\s*(.*)$/.exec(line);
    if (!m) continue;
    // "value   # comment" and "'value' # comment" both mean value
    const quoted = /^(["'])(.*?)\1\s*(?:#.*)?$/.exec(m[2]);
    const value = quoted ? quoted[2] : m[2].replace(/(^|\s+)#.*$/, "");
    if (process.env[m[1]] === undefined || process.env[m[1]] === "") process.env[m[1]] = value;
  }
}
loadEnv();
