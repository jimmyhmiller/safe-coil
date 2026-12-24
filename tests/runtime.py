#!/usr/bin/env python3
"""Run checked programs in release and sanitizer builds. COIL selects the compiler."""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
CASES = {
    "ok_value_argument": (0, b"19\n97\n19\n75\n5\n"),
    "ok_closure": (0, b"12 21 11 12\n"),
    "ok_closure_generic": (0, b"2\n1\n101\n"),
    "ok_closure_once": (0, b"4 12 3\n"),
    "ok_closure_thread": (0, b"7\n"),
    "ok_dyn": (0, b"3\n4\n11\n14\n16\n"),
    "ok_linear": (45, b""),
    "ok_map": (37, b"alan was 41\n2 37 false\n50 5000\n"),
    "ok_print_literal": (0, b"text 5\n"),
    "ok_sync": (0, b"40000 1999000\n"),
}


def run(path, status, expected):
    modes = ["release", "address", "undefined"]
    source = path.read_text()
    if any(name in source for name in ("safe.thread", "safe.par", "safe.sync")):
        modes.append("thread")
    for mode in modes:
        flags = ["--release"] if mode == "release" else ["-O1", "--sanitize=" + mode]
        cmd = [os.environ.get("COIL", "coil"), "run", str(path), "--use", "safe.check", *flags]
        result = subprocess.run(cmd, cwd=ROOT, input=b"", capture_output=True, timeout=300)
        if (result.returncode != status or result.stderr or
                (expected is not None and result.stdout != expected)):
            raise SystemExit(
                f"{path.name} {mode}: expected exit {status} and {expected!r}, "
                f"got exit {result.returncode}, stdout {result.stdout!r}, stderr {result.stderr!r}"
            )
        if expected is None:
            if not result.stdout:
                raise SystemExit(f"{path.name} had no output")
            expected = result.stdout
    print(path.name, *modes, flush=True)
    return len(modes)


if __name__ == "__main__":
    total = 0
    for name, (status, expected) in CASES.items():
        total += run(ROOT / "tests" / "cases" / (name + ".coil"), status, expected)
    for example in sorted((ROOT / "examples").glob("*.coil")):
        total += run(example, 0, None)
    print(f"{total} checked executions passed")
