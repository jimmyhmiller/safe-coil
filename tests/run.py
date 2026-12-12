#!/usr/bin/env python3
"""Run the checker over tests/cases. A file `ok_*.coil` must pass. A file `bad_*.coil`
must compile without the checker and be refused by it, with a `safe:` error. A file
`no_*.coil` is one the compiler itself must refuse: a rule safe Coil leaves to it.
Where multiple checks cover one refusal, a ';; expect-safe: ' line asks for
one specific diagnostic. COIL names the compiler to use when it is not on PATH."""
import concurrent.futures, subprocess, sys, os, glob
here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(here)
def check(path, use):
    cmd = [os.environ.get("COIL", "coil"), "check", path] + (["--use", "safe.check"] if use else [])
    r = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr
def judge(path):
    name = os.path.basename(path)
    plain, plain_out = check(path, False)
    code, out = check(path, True)
    for status, text in [(plain, plain_out), (code, out)]:
        if status and (status != 1 or not any(l.startswith("error:") for l in text.splitlines())):
            return name, f"COMPILER FAILED (exit {status})", text
    if name.startswith("no_"):
        verdict = "ok" if plain and code else "COMPILES"
    elif plain != 0:
        verdict = "DOES NOT COMPILE"
    elif name.startswith("ok_"):
        verdict = "ok" if code == 0 else "REFUSED"
    elif code == 0:
        verdict = "ACCEPTED"
    else:
        errors = [l for l in out.splitlines() if l.startswith("error: safe:")]
        verdict = "ok" if errors else "WRONG DIAGNOSTIC"
        with open(path) as source:
            for line in source:
                if line.startswith(";; expect-safe: "):
                    want = line[len(";; expect-safe: "):].strip()
                    if not any(l.startswith("error: safe: " + want) for l in errors):
                        verdict = "MISSING DIAGNOSTIC " + want
                        break
    return name, verdict, plain_out if plain else out
failed = 0
names = sys.argv[1:] or sorted(glob.glob(os.path.join(here, "cases", "*.coil")))
with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
    for name, verdict, out in pool.map(judge, names):
        if verdict != "ok":
            failed += 1
            print(f"{name}: {verdict}\n{out}")
print(f"{len(names) - failed} of {len(names)} cases behave as intended")
sys.exit(1 if failed else 0)
