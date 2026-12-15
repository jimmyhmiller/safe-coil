#!/usr/bin/env python3
"""Exercise the checker used for the release builds, including its trust boundary."""
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

# A Safe Coil error's first line: `error[S0001]: …`, or `error: … [S0716]`.
SAFE_ERROR = re.compile(r"^error(\[S[0-9]{4}\]: .*|: .* \[S[0-9]{4}\])$")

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
        assert any(SAFE_ERROR.match(line) and diagnostic in line
                   for line in report.splitlines()), (command, diagnostic, report)
        assert str(path.name) in report, report


def check_build(root):
    """The release wrapper enforces strict even without the manifest default."""
    (root.parent / "meta-meta-coil").symlink_to(SAFE.parent / "meta-meta-coil", target_is_directory=True)
    project = root / "bench/blood"
    for package in (SAFE, SAFE / "optional/compression", HERE):
        local = root / package.relative_to(SAFE)
        shutil.copytree(package / "src", local / "src")
        shutil.copyfile(package / "Coil.toml", local / "Coil.toml")
    for script in ("reference.py", "build.py"):
        shutil.copyfile(HERE / script, project / script)
    manifest = project / "Coil.toml"
    text = manifest.read_text()
    assert text.count('use = ["safe.strict"]') == 1
    manifest.write_text(text.replace('use = ["safe.strict"]', "use = []"))
    source = project / "src/cfd.coil"
    binary = root / "out/cfd"
    stamp = binary.with_suffix(".build.json")
    cmd = [sys.executable, "build.py", "--compiler", COIL, "--bin", str(binary.parent), "fd"]
    probe = PROBE.replace("race.contract", "race.cfd")
    source.write_text(probe.replace("BODY", "v"))
    r = subprocess.run(cmd, cwd=project, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    subprocess.run([binary], check=True, timeout=10)
    published = binary.read_bytes(), stamp.read_bytes()
    for body, reason in [("(unsafe v)", "[S0503]"),
                         ("(primitive/load q)", "[S0409]")]:
        source.write_text(probe.replace("BODY", body))
        r = subprocess.run(cmd, cwd=project, capture_output=True, text=True, timeout=120)
        report = r.stdout + r.stderr
        assert r.returncode and any(SAFE_ERROR.match(line) and reason in line
                                    for line in report.splitlines()), report
        assert (binary.read_bytes(), stamp.read_bytes()) == published


def main():
    count = 0
    with tempfile.TemporaryDirectory(prefix="race-boundary-") as d:
        check_build(Path(d) / "release")
        count += 3
        path = Path(d) / "contract.coil"
        for body in ["(unsafe 1)", "(unsafe v)", "(unsafe (primitive/load q))",
                     "(do (unsafe v) 7)", "(if true (unsafe 7) v)"]:
            path.write_text(PROBE.replace("BODY", body))
            check(path, "safe.check", cwd=SAFE)
            for gate in (None, "safe.strict"):
                check(path, gate, "[S0503]")
            count += 3
        # Only the generated operations in a library macro are trusted.
        # A value expression spliced into the same expansion stays checked.
        path.write_text("""(module race.contract)
(import "safe.core" :use [unsafe])
(import "safe.local" :use [deflocal])
(deflocal initial i64 (unsafe 42))
(defn main [] (-> i64) 0)
""")
        check(path, "safe.check", cwd=SAFE)
        for gate in (None, "safe.strict"):
            check(path, gate, "[S0503]")
        count += 3
        # No application name grants permission to vouch, including the
        # original adapters and a program that reuses a library name.
        for module in ["race.io", "race.darwin", "race.process", "race.duterm",
                       "race.compression", "race.entry", "safe.io", "safe.compression", "safe.check"]:
            path.write_text(PROBE.replace("race.contract", module).replace("BODY", "(unsafe 1)"))
            check(path, cwd=SAFE)
            for gate in (None, "safe.strict"):
                check(path, gate, "[S0503]")
            count += 3
        # These are valid ordinary Coil expressions. The strict policy
        # keeps native handles, string storage and raw helpers private.
        for body, reason in [
            ("(let [out (file/Output :fd 1 :owned false)] (file/output-fd out))", "[S0505]"),
            ("(let [f (file/stdin)] (.fd f))", "[S0504]"),
            ("(let [(mut f) (file/stdin)] (set! (.done f) true) v)", "[S0504]"),
            ("(let [s (Str::new)] (field (field (field s in) bytes) count))", "[S0504]"),
            ("(let [s (StrIn::new-in [heap/Heap] (heap/Heap))] (StrIn::raw s) v)", "[S0507]"),
            ("(do (heap/room-in [u8 heap/Heap] (heap/Heap) 1) v)", "[S0506]"),
        ]:
            source = PROBE.replace("(defn test", """(import "safe.io" :as file)
(import "safe.str" :use [Str StrIn])
(import "safe.alloc" :as heap)
(defn test""")
            path.write_text(source.replace("BODY", body))
            check(path, cwd=SAFE)
            for gate in (None, "safe.strict"):
                check(path, gate, reason)
            count += 3
        for body, reason in [
            ("(primitive/load q)", "[S0409]"),
            ("(: (primitive/load q) i64)", "[S0409]"),
            ("(do (simd/vloadu [u8 16] bytes) v)", "[S0401]"),
        ]:
            path.write_text(PROBE.replace("BODY", body))
            check(path, cwd=SAFE)
            check(path, "safe.check", reason, cwd=SAFE)
            for gate in (None, "safe.strict"):
                check(path, gate, reason)
            count += 4
    for sample in ["tests/cases/ok_closure_once.coil", "tests/cases/ok_slice_read.coil",
                   "tests/cases/ok_print_literal.coil", "tests/cases/ok_copy_then_write.coil",
                   "tests/cases/ok_local.coil", "tests/cases/ok_par.coil",
                   "examples/wordcount.coil", "examples/msort.coil"]:
        check(SAFE / sample, "safe.strict")
        count += 1
    check(SAFE / "tests/cases/bad_buffered_read.coil", "safe.strict", "[S0001]")
    count += 1
    for sample in ["bad_dyn_from_raw.coil", "bad_dyn_return.coil"]:
        check(SAFE / "tests/cases" / sample, "safe.strict", "[S0404]")
        count += 1
    print(f"{count} boundary checks passed")


if __name__ == "__main__":
    main()
