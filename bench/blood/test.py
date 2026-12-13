#!/usr/bin/env python3
"""Run the checked CLI, terminal and accounting suites on local temporary data."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from reference import BUILD, HERE, PINS, verify


def run(script, *args):
    print(f"\n{script}", flush=True)
    subprocess.run([sys.executable, HERE / "tests" / script, *args], cwd=HERE, check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tools", nargs="*", help="default: " + " ".join(PINS))
    ap.add_argument("--bin", type=Path, default=BUILD / "release")
    ap.add_argument("--reference", type=Path, default=BUILD / "reference")
    ap.add_argument("--fuzz", type=int, default=0, help="extra seeded awk programs")
    ap.add_argument("--expressions", type=int, default=0, help="extra arithmetic programs")
    ap.add_argument("--one-true-awk", type=Path, help="pinned upstream testdir, see cawk.md")
    ap.add_argument("--one-true-awk-tables", type=Path, help="pinned upstream testdir with AWK tables")
    ap.add_argument("--grapheme-tests", type=Path, help="Unicode 17 GraphemeBreakTest.txt, see cgrep.md")
    args = ap.parse_args()
    if not __debug__:
        ap.error("tests require Python assertions")
    if args.fuzz < 0 or args.expressions < 0:
        ap.error("negative test count")
    tools = args.tools or list(PINS)
    if any(tool not in PINS for tool in tools):
        ap.error("expected command names from " + ", ".join(PINS))
    if "awk" not in tools and (args.fuzz or args.expressions or args.one_true_awk or args.one_true_awk_tables):
        ap.error("the extra awk checks need awk in the selection")
    if "grep" not in tools and args.grapheme_tests:
        ap.error("the grapheme checks need grep in the selection")
    # Make sanitizer findings fatal even on paths expected to report an error.
    for name in ("ASAN_OPTIONS", "TSAN_OPTIONS", "UBSAN_OPTIONS"):
        opts = os.environ.get(name, "")
        os.environ[name] = (opts + ":" if opts else "") + "halt_on_error=1:exitcode=86"
    run("boundary.py")
    for tool in tools:
        name = "c" + tool
        # Exercise the ordinary policy alongside strict in a debug check.
        # The build has already enforced strict at its own settings.
        subprocess.run([os.environ.get("COIL", "coil"), "check", f"src/{name}.coil",
                        "--use", "safe.check"], check=True, cwd=HERE)
        files = ["--bin", args.bin.resolve() / name, "--reference", verify(args.reference.resolve(), tool)]
        extra = []
        if tool == "awk":
            extra += ["--fuzz", str(args.fuzz), "--expressions", str(args.expressions)]
            if args.one_true_awk:
                extra += ["--one-true-awk", args.one_true_awk.resolve()]
            if args.one_true_awk_tables:
                extra += ["--one-true-awk-tables", args.one_true_awk_tables.resolve()]
        elif tool == "grep" and args.grapheme_tests:
            extra += ["--grapheme-tests", args.grapheme_tests.resolve()]
        run(name + ".py", *files, *extra)
        if tool == "du":
            run("duui.py", *files)
    print("\nAll requested suites passed", flush=True)


if __name__ == "__main__":
    main()
