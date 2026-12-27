#!/usr/bin/env bash
# One command for everything: static check, the local test suite, a rehearsal of the live run, then the live Studionet run.
#   bash scripts/run-all.sh                 all of it
#   bash scripts/run-all.sh --only life     extra arguments go to the live run (scripts/e2e.mjs)
#   SKIP_LOCAL=1 bash scripts/run-all.sh    live run only
#   SKIP_LIVE=1  bash scripts/run-all.sh    local checks only (no network needed after the first GenVM download)
# Accounts are read from the environment (Codespaces secrets) or from .env (created by `npm run keys`).
cd "$(dirname "$0")/.." || exit 1
mkdir -p reports artifacts
STAMP="$(date -u +%Y-%m-%dT%H-%M-%S)"
LINT="skipped"; ABI="skipped"; TESTS="skipped"; SELF="skipped"; REHEARSAL="skipped"; LIVE="skipped"

# The node scripts read .env themselves and never override what the shell or a Codespaces secret already set, so this
# file is not sourced here (sourcing it would do exactly that). Only the presence of the keys is asked for.
have_keys() {
  node -e 'import("./scripts/env.mjs").then(() => process.exit(["SPONSOR", "ALICE", "BOB", "CAROL", "STRANGER"].every((n) => /^0x[0-9a-fA-F]{64}$/.test(process.env[n + "_KEY"] ?? "")) ? 0 : 1))'
}

if [ "${SKIP_LOCAL:-0}" != "1" ]; then
  echo "== static check of the contract"
  if command -v genvm-lint >/dev/null 2>&1; then LINT="$(genvm-lint lint contracts/proctor.py >&2 && echo passed || echo FAILED)"; else echo "genvm-lint is not installed (run: bash scripts/setup.sh)"; LINT="not installed"; fi

  echo; echo "== local test suite: the contract in direct mode, scripted model (no network)"
  if python3 -m pytest -q --junitxml="reports/local-tests-$STAMP.xml"; then TESTS="passed"; else TESTS="FAILED"; fi

  echo; echo "== offline check of the scripts' own rules (hashes, champion and payout predictions, fee shapes)"
  if node scripts/selfcheck.mjs; then SELF="passed"; else SELF="FAILED"; fi

  echo; echo "== rehearsal of the live run against the contract in direct mode (the same script, no network)"
  if node scripts/e2e.mjs --local >"reports/rehearsal-$STAMP.log" 2>&1; then REHEARSAL="passed"; else REHEARSAL="FAILED"; fi
  tail -n 2 "reports/rehearsal-$STAMP.log"

  echo; echo "== interface of the contract (artifacts/proctor.abi.json)"
  if python3 scripts/schema.py; then ABI="passed"; else ABI="FAILED"; fi
fi

if [ "${SKIP_LIVE:-0}" != "1" ]; then
  echo; echo "== live run on Studionet (this takes about 40 minutes: the contest windows are real time)"
  if ! have_keys; then
    echo "The account keys are not all set. Run 'npm run keys' (or add Codespaces secrets), then run this again."
    LIVE="not run (no keys)"
  elif [ ! -d node_modules/genlayer-js ]; then
    echo "node packages are missing (run: bash scripts/setup.sh)"; LIVE="not run (no packages)"
  else
    if node scripts/e2e.mjs "$@"; then LIVE="passed"; else LIVE="FAILED"; fi
  fi
fi

SUMMARY="reports/summary-$STAMP.md"
{
  echo "# Proctor run summary"
  echo
  echo "- time (UTC): $STAMP"
  echo "- static check: $LINT"
  echo "- local tests: $TESTS (junit: reports/local-tests-$STAMP.xml)"
  echo "- offline script checks: $SELF"
  echo "- rehearsal of the live run (direct mode): $REHEARSAL"
  echo "- contract interface: $ABI"
  echo "- live Studionet run: $LIVE (latest report: $(ls -t reports/proctor-e2e-*.md 2>/dev/null | head -1))"
} > "$SUMMARY"
echo; echo "== summary"; cat "$SUMMARY"
case "$LINT$TESTS$SELF$REHEARSAL$ABI$LIVE" in *FAILED*) exit 1 ;; esac
exit 0
