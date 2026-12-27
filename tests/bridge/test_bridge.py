"""A local stand-in for Studionet, used by `node scripts/e2e.mjs --local`.

It is not a test. Run on its own it skips; the end-to-end script starts it with PROCTOR_BRIDGE=1 and talks to it over
a pipe on file descriptor 3 (requests) and stdout (answers, prefixed with "@@" so pytest's own output can be ignored),
one JSON object per line. Descriptor 0 is not usable: the direct runner swaps it while it loads a contract.

What it gives the script: the real contract code in direct mode, a clock the script can move, native balances that follow
deposits, payouts and a flat fee per write, and a scripted model (the script tells it, per policy, what to answer).
Value behaves as on Studio: it moves into the contract before the method runs and stays there if the method fails.
What it cannot give: anything about the real network (fees, consensus, receipts, latency, the real model).
"""

import json
import os
import re
import sys
from datetime import datetime, timezone

import pytest

from conftest import GEN, T0, Wire, deploy, fence, hx

FEE = 150_000_000_000_000  # a flat fee per write, about what a Studionet write costs
VIEWS = {
    "get_contest", "list_contests", "contests_of", "entry_of", "commitment_of", "set_commitment_of", "check_set",
    "preview", "credit_of", "refusal_of", "record_of", "stats", "solvency",
}


def _convert(value):
    if isinstance(value, dict) and set(value) == {"$int"}:
        return int(value["$int"])
    if isinstance(value, list):
        return [_convert(v) for v in value]
    return value


def test_serve(direct_vm, direct_deploy):
    if os.environ.get("PROCTOR_BRIDGE") != "1":
        pytest.skip("only started by scripts/e2e.mjs --local")
    vm = direct_vm
    contract = deploy(direct_deploy, direct_vm)
    out = sys.__stdout__
    requests = os.fdopen(3, "r", encoding="utf-8")

    def say(payload):
        out.write("@@" + json.dumps(payload) + "\n")
        out.flush()

    clock = T0
    balances = {}
    held = 0  # what the contract holds: deposits minus payouts
    calls = 0

    def warp_to(seconds):
        nonlocal clock
        clock = max(clock, int(seconds))
        vm.warp(datetime.fromtimestamp(clock, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    warp_to(clock)
    say({"ready": True})

    for line in requests:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        op = msg["op"]
        if op == "quit":
            break
        if op == "now":
            say({"ok": True, "result": clock})
        elif op == "warp":
            warp_to(clock + int(msg["seconds"]))
            say({"ok": True, "result": clock})
        elif op == "fund":
            key = msg["who"].lower()
            balances[key] = balances.get(key, 0) + int(msg["wei"])
            say({"ok": True, "result": str(balances[key])})
        elif op == "balance":
            key = msg["who"].lower()
            say({"ok": True, "result": str(held if key == "local-contract" else balances.get(key, 0))})
        elif op == "teach":
            vm.clear_mocks()
            for row in msg["table"]:
                vm.mock_llm(re.escape(row["prefix"]), fence(row["label"]))
            say({"ok": True, "result": len(msg["table"])})
        elif op == "call":
            fn = msg["fn"]
            args = [_convert(a) for a in msg["args"]]
            sender = msg["sender"].lower()
            value = int(msg.get("value", "0"))
            is_view = fn in VIEWS
            if not is_view:
                calls += 1
                if balances.get(sender, 0) < value + FEE:
                    say({"ok": False, "error": "insufficient funds for value and fees", "n": calls})
                    continue
                warp_to(clock + 3)  # a write takes a moment
            vm.sender = bytes.fromhex(sender[2:])
            vm.value = value
            sent_before = len(Wire.sent)
            try:
                result = getattr(contract, fn)(*args)
            except Exception as err:  # a refused call: the contract's own message
                vm.value = 0
                if not is_view:  # as on Studio: a failed call does not give the value back
                    balances[sender] -= FEE + value
                    held += value
                say({"ok": False, "error": str(err), "n": calls})
                continue
            vm.value = 0
            if not is_view:
                balances[sender] -= FEE + value
                held += value
                for who, amount in Wire.sent[sent_before:]:
                    balances[who] = balances.get(who, 0) + amount
                    held -= amount
            say({"ok": True, "result": result if isinstance(result, (str, int, type(None))) else str(result), "n": calls})
        else:
            say({"ok": False, "error": f"unknown op {op}"})
