"""Writes artifacts/proctor.abi.json, the public interface of contracts/proctor.py as GenVM reads it, and checks it.

`genvm-lint lint` checks the code; this checks the interface: the exact list of public methods, which of them are
payable, and which are views. It runs the SDK's own schema generator on the contract class, so what is written here is
what a deployment would publish.

    python3 scripts/schema.py
"""

import importlib.util
import json
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contracts" / "proctor.py"
OUT = ROOT / "artifacts" / "proctor.abi.json"
VERSION = os.environ.get("GENVM_VERSION", "v0.6.0-rc16")

WRITES = {"open_contest", "cancel", "reveal_exam", "commit", "reveal", "evaluate", "settle", "collect", "probe", "consult"}
VIEWS = {
    "get_contest", "list_contests", "contests_of", "entry_of", "commitment_of", "set_commitment_of", "check_set",
    "preview", "credit_of", "refusal_of", "record_of", "stats", "solvency",
}
PAYABLE = {"open_contest", "commit"}


def load():
    os.environ["GENERATING_DOCS"] = "true"
    from gltest.direct.sdk_loader import setup_sdk_paths

    setup_sdk_paths(CONTRACT, VERSION)
    wasi = types.ModuleType("_genlayer_wasi")  # the host side of the VM does not exist here; the schema never calls it
    wasi.__getattr__ = lambda name: (lambda *a, **k: None)
    sys.modules["_genlayer_wasi"] = wasi
    spec = importlib.util.spec_from_file_location("_contract_proctor_schema", CONTRACT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    from genlayer._internal.get_schema import get_schema

    return get_schema(module.Proctor)


def main() -> int:
    schema = load()
    methods = schema["methods"]
    problems = []
    names = set(methods)
    if names != WRITES | VIEWS:
        problems.append(f"public methods differ: missing {sorted((WRITES | VIEWS) - names)}, unexpected {sorted(names - (WRITES | VIEWS))}")
    for name, spec in methods.items():
        if name in VIEWS and not spec.get("readonly"):
            problems.append(f"{name} should be a view")
        if name in WRITES and spec.get("readonly"):
            problems.append(f"{name} should be a write")
        if bool(spec.get("payable")) != (name in PAYABLE) and name in WRITES:
            problems.append(f"{name}: payable is {spec.get('payable')}, expected {name in PAYABLE}")
    if schema["ctor"]["params"]:
        problems.append("the constructor should take no arguments")
    if problems:
        print("The interface is not what the live scripts expect:")
        for p in problems:
            print(f"  - {p}")
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
    print(f"{OUT.relative_to(ROOT)}: {len(WRITES)} writes ({', '.join(sorted(PAYABLE))} payable), {len(VIEWS)} views, constructor without arguments")
    return 0


if __name__ == "__main__":
    sys.exit(main())
