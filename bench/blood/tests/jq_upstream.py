#!/usr/bin/env python3
"""Run jq's .test fixtures through one CLI or compare all four local tools.

This is a compatibility report. Successful filters must exit zero and return
exactly the expected sequence of JSON values. Compilation failures must exit
three. Compile diagnostics must be present, but their wording is not compared.
Errors caught by a filter are ordinary output and compared verbatim.
The test directory can contain jq and JSON modules and should be trusted.
"""

import argparse
import json
import resource
import subprocess
import tempfile
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path


def skip(line):
    text = line.lstrip(b" \t")
    return not text or text.startswith(b"#")


def cases(source):
    """Keep the byte order mark, Unicode line separators and control bytes."""
    lines = iter(enumerate(source.read_bytes().split(b"\n"), start=1))
    reject = False
    for number, program in lines:
        if skip(program):
            continue
        if program in (b"%%FAIL", b"%%FAIL IGNORE MSG"):
            reject = True
            continue
        data = b"null" if reject else next(lines)[1]
        expected = []
        for _, line in lines:
            if skip(line):
                break
            if not reject:
                expected.append(parse(line))
        yield number, reject, program, data, expected
        reject = False


def reject_constant(token):
    raise ValueError(f"non-JSON constant {token!r}")


def parse(text):
    return json.loads(text, parse_float=Decimal, parse_int=Decimal, parse_constant=reject_constant)


def equivalent(actual, expected):
    # Python's ordinary equality treats true and 1 as equal.
    if type(actual) is not type(expected):
        return False
    if isinstance(actual, list):
        return len(actual) == len(expected) and all(map(equivalent, actual, expected))
    if isinstance(actual, dict):
        return actual.keys() == expected.keys() and all(
            equivalent(value, expected[key]) for key, value in actual.items()
        )
    return actual == expected


def limits():
    cap = 4 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def wait(child, timeout):
    # Watch the resident set for pathological expansions like very sparse
    # array updates. Sampling RSS is a soft guard, not a hard memory limit.
    deadline = time.monotonic() + timeout
    while child.poll() is None:
        try:
            return child.wait(timeout=0.03)
        except subprocess.TimeoutExpired:
            if time.monotonic() >= deadline:
                child.kill()
                child.wait()
                return "timeout"
            sample = subprocess.run(
                ["/bin/ps", "-o", "rss=", "-p", str(child.pid)],
                capture_output=True,
            ).stdout.strip()
            if sample.isdigit() and int(sample) > 512 * 1024:
                child.kill()
                child.wait()
                return "memory"
    return child.returncode


def check(command, workdir, timeout, reject, program, data, expected):
    with (
        tempfile.TemporaryFile() as source,
        tempfile.TemporaryFile() as out,
        tempfile.TemporaryFile() as err,
    ):
        source.write(data + b"\n")
        source.seek(0)
        with subprocess.Popen(
            [*command, "-c", "--", program],
            stdin=source,
            stdout=out,
            stderr=err,
            cwd=workdir,
            env={"LC_ALL": "C", "PATH": "/usr/bin:/bin", "PAGER": "less", "TZ": "UTC"},
            preexec_fn=limits,
        ) as child:
            status = wait(child, timeout)
        if reject:
            return "pass" if status == 3 and err.tell() and not out.tell() else f"wanted rejection, exit {status}"
        if status != 0:
            return f"exit {status}"
        out.seek(0)
        lines = out.read().split(b"\n")
        if lines[-1] or len(lines) - 1 != len(expected):
            return "result count"
        try:
            values = [parse(line) for line in lines[:-1]]
        except (ValueError, RecursionError):
            return "invalid output"
        return "pass" if equivalent(values, expected) else "different value"


def run_suite(binary, suite, modules, timeout, failures):
    total = Counter()
    passed = set()
    command = [binary]
    if modules is not None:
        command.extend(["-L", modules])
    with tempfile.TemporaryDirectory(prefix="jq-cases-") as workdir:
        for source, fixtures in suite:
            counts = Counter()
            for number, reject, program, data, expected in fixtures:
                result = check(command, workdir, timeout, reject, program, data, expected)
                counts[result] += 1
                if result == "pass":
                    passed.add((source.name, number))
                elif failures:
                    print(f"{source.name}:{number} {result} {program[:100]!r}")
            print(f"{source.name} matched {counts['pass']}/{sum(counts.values())}")
            total.update(counts)
    count = sum(total.values())
    print(f"{binary.name} matched {total['pass']}/{count} fixtures")
    for label, number in sorted(total.items()):
        if label != "pass":
            print(f"  {number} {label}")
    return passed


def compare(results, count, failures):
    coil = results["cjq"]
    for name, other in results.items():
        if name == "cjq":
            continue
        print(f"cjq vs {name}  both {len(coil & other)}  cjq only {len(coil - other)}  "
              f"{name} only {len(other - coil)}  neither {count - len(coil | other)}")
        if failures:
            for source, number in sorted(other - coil):
                print(f"  {name} passed and cjq missed {source}:{number}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--bin", type=Path, help="path to the CLI")
    choice.add_argument("--compare", type=Path, metavar="BUILD_DIR",
                        help="directory containing release/cjq, reference/bjq and upstream/bin/{jq,jaq}")
    parser.add_argument("--test-dir", type=Path, required=True, help="local jq tests directory")
    parser.add_argument("--timeout", type=float, default=2, help="seconds per filter")
    parser.add_argument(
        "--without-module-path", action="store_true",
        help="with --bin, omit -L for CLIs without module support, keeping all module tests",
    )
    parser.add_argument("--failures", action="store_true", help="list each mismatch and its filter")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    tests = sorted(args.test_dir.glob("*.test"))
    if not tests:
        parser.error("no .test files found")
    # Read once so every process sees the same inputs and expected values.
    suite = [(source, list(cases(source))) for source in tests]
    count = sum(len(fixtures) for _, fixtures in suite)
    if not count:
        parser.error("no fixtures found")
    modules = (args.test_dir / "modules").resolve()
    if args.compare:
        if args.without_module_path:
            parser.error("--compare automatically omits -L for bjq only")
        if not modules.is_dir():
            parser.error("--compare requires the modules directory from jq's tests")
        paths = ("release/cjq", "reference/bjq", "upstream/bin/jq", "upstream/bin/jaq")
        tools = [(args.compare / path, None if path == "reference/bjq" else modules)
                 for path in paths]
    else:
        tools = [(args.bin, None if args.without_module_path or not modules.is_dir() else modules)]
    for binary, _ in tools:
        if not binary.is_file():
            parser.error(f"missing executable {binary}")
    results = {}
    for binary, library in tools:
        if args.compare:
            print(f"\n{binary.name}", flush=True)
        results[binary.name] = run_suite(binary.resolve(), suite, library, args.timeout, args.failures)
    if args.compare:
        compare(results, count, args.failures)
    raise SystemExit(any(len(passed) != count for passed in results.values()))


if __name__ == "__main__":
    main()
