#!/usr/bin/env python3
"""Run the checker over tests/cases. Each ok_ case must pass. Each bad_ case
must compile without the checker and be refused by it, with matching text and
JSON diagnostics. A no_ case is already rejected without the checker.

';; expect-safe: S0001 [fragment]' requires that code and optionally a
fragment of its message or notes. COIL names the compiler to use.
"""
import concurrent.futures
import glob
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
from diagnostics import agree, safe_errors  # noqa: E402

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(here)


def check(path, use):
    cmd = [os.environ.get("COIL", "coil"), "check", path]
    if use:
        cmd += ["--use", "safe.check", "--lint-param", "safe.diagnostics=json"]
    return subprocess.run(cmd, cwd=root, capture_output=True, text=True)


def validate(path, result):
    """Keep source positions and both output channels honest across all cases."""
    try:
        diagnostics = [json.loads(line) for line in result.stdout.splitlines()]
    except ValueError:
        return "INVALID JSON"
    errors = safe_errors(result.stderr)
    if not diagnostics or len(diagnostics) != len(errors):
        return "WRONG DIAGNOSTIC COUNT"
    for d in diagnostics:
        if not (d["source"] == "safe" and d["version"] == 1 and d["severity"] == "error"
                and re.fullmatch("S[0-9]{4}", d["code"]) and d["message"] and d["help"]
                and isinstance(d["details"], dict)
                and all(isinstance(v, str) for v in d["details"].values())):
            return "INVALID DIAGNOSTIC"
        for label in d["related"]:
            if not label["role"] or not label["message"] or label["message"] not in result.stderr:
                return "INVALID LABEL"
        for span in [d["primary"]] + [label["span"] for label in d["related"]]:
            if (not span or os.path.basename(span["file"]) != os.path.basename(path)
                    or min(span["line"], span["column"], span["end_column"]) < 1
                    or (span["line"], span["column"]) >= (span["end_line"], span["end_column"])):
                return "WRONG SOURCE LOCATION"
    problem = agree(path, result, diagnostics)
    if problem:
        return "TEXT AND JSON DISAGREE: " + problem
    with open(path) as source:
        for line in source:
            if line.startswith(";; expect-safe: "):
                want = line[len(";; expect-safe: "):].strip()
                code, _, text = want.partition(" ")
                if not any(d["code"] == code and
                           (text in d["message"] or any(text in n["message"] for n in d["related"]))
                           for d in diagnostics):
                    return "MISSING DIAGNOSTIC " + want
    return "ok"


def judge(path):
    name = os.path.basename(path)
    plain = check(path, False)
    checked = check(path, True)
    for r in [plain, checked]:
        if r.returncode and (r.returncode != 1 or not any(
                line.startswith(("error:", "error[")) for line in r.stderr.splitlines())):
            return name, f"COMPILER FAILED (exit {r.returncode})", r.stdout + r.stderr
    if name.startswith("no_"):
        verdict = "ok" if plain.returncode and checked.returncode else "COMPILES"
    elif plain.returncode:
        verdict = "DOES NOT COMPILE"
    elif name.startswith("ok_"):
        verdict = "REFUSED" if checked.returncode else "UNEXPECTED REPORT" if checked.stdout else "ok"
    elif not checked.returncode:
        verdict = "ACCEPTED"
    else:
        verdict = validate(path, checked)
    report = plain if plain.returncode else checked
    return name, verdict, report.stdout + report.stderr


failed = 0
names = sys.argv[1:] or sorted(glob.glob(os.path.join(here, "cases", "*.coil")))
with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
    for name, verdict, out in pool.map(judge, names):
        if verdict != "ok":
            failed += 1
            print(f"{name}: {verdict}\n{out}")
print(f"{len(names) - failed} of {len(names)} cases behave as intended")
sys.exit(1 if failed else 0)
