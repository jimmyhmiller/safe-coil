#!/usr/bin/env python3
"""Exercise the checker used for the release builds, including its trust boundary."""
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parents[1]
COIL = os.environ.get("COIL", "coil")
SAFE = HERE.parents[1]
PROBE = """(module race.contract)
(import "safe.core" :use [unsafe])
(import "coil.primitive" :as primitive)
(import "coil.simd" :as simd)
(defn test [(q (ptr i64)) (bytes (ptr u8))] (-> i64) (let [v 7] BODY))
(defn main [] (-> i64) 0)
"""


def check(path, use=None, diagnostic=None, *, cwd=HERE):
    command = [COIL, "check", str(path)]
    if use:
        command += ["--use", use]
    r = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=120)
    report = r.stdout + r.stderr
    assert r.returncode == (1 if diagnostic else 0), (command, r.returncode, report)
    if diagnostic:
        assert any(line.startswith("error: safe:") and diagnostic in line
                   for line in report.splitlines()), (command, diagnostic, report)
        assert str(path.name) in report, report


def main():
    count = 0
    with tempfile.TemporaryDirectory(prefix="race-boundary-") as d:
        path = Path(d) / "contract.coil"
        for body in ["(unsafe 1)", "(unsafe v)", "(unsafe (primitive/load q))",
                     "(do (unsafe v) 7)", "(if true (unsafe 7) v)"]:
            path.write_text(PROBE.replace("BODY", body))
            check(path, "safe.check", cwd=SAFE)
            for gate in (None, "race.checked"):
                check(path, gate, "this module may not vouch")
            count += 3
        for body, reason in [
            ("(primitive/load q)", "load through a raw pointer"),
            ("(: (primitive/load q) i64)", "load through a raw pointer"),
            ("(do (simd/vloadu [u8 16] bytes) v)", "coil.simd.vloadu"),
        ]:
            path.write_text(PROBE.replace("BODY", body))
            check(path, cwd=SAFE)
            check(path, "safe.check", reason, cwd=SAFE)
            for gate in (None, "race.checked"):
                check(path, gate, reason)
            count += 4
    for sample in ["tests/cases/ok_closure_once.coil", "tests/cases/ok_slice_read.coil",
                   "tests/cases/ok_print_literal.coil", "tests/cases/ok_copy_then_write.coil",
                   "examples/wordcount.coil"]:
        check(SAFE / sample, "race.checked")
        count += 1
    for sample in ["bad_dyn_from_raw.coil", "bad_dyn_return.coil"]:
        check(SAFE / "tests/cases" / sample, "race.checked", "a trait object made from")
        count += 1
    print(f"{count} boundary checks passed")


if __name__ == "__main__":
    main()
