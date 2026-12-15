#!/usr/bin/env python3
"""Build independent Safe Coil clients. Pass --compression to include native codecs."""
import argparse
import bz2
import gzip
import json
import lzma
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
COIL = os.environ.get("COIL", "coil")
DARWIN = platform.system() == "Darwin" and platform.machine() == "arm64"
MODES = ("release", "address", "undefined", "thread")
TRAPS = {
    b"word": b"8-byte load at offset 9223372036854775807",
    b"bytes16": b"16-byte load at offset 9223372036854775807",
    b"short": b"16-byte load at offset 1 is outside",
    b"u32": b"4-byte load at offset -9223372036854775808",
    b"range": b"the range -9223372036854775808 to 9223372036854775807",
    b"length": b"string capacity overflow",
}


def run(directory, *args, data=b"", env=None, success=True):
    result = subprocess.run(args, cwd=directory, capture_output=True, timeout=300,
                            input=data, env=env)
    if success and result.returncode:
        raise SystemExit(f"{args} returned {result.returncode}\n"
                         + (result.stdout + result.stderr).decode(errors="replace"))
    return result


def expect(result, output):
    if result.stdout != output or result.stderr:
        raise SystemExit(f"{result.args} expected {output!r}, "
                         f"got {result.stdout!r} and {result.stderr!r}")


def readme_examples(parent):
    """Run the two examples and make the edits suggested in the README."""
    readme = (ROOT / "README.md").read_text()
    points, ticket = re.findall(r"^```clojure\n(.*?)^```", readme, re.M | re.S)
    conflict, unused = re.findall(r"^```text\n(.*?)^```", readme, re.M | re.S)
    reference = (ROOT / "REFERENCE.md").read_text()
    ticket_json = json.loads(re.search(r"^```json\n(.*?)^```", reference, re.M | re.S)[1])
    manifest_text, = re.findall(r"^```toml\n(.*?)^```", readme, re.M | re.S)
    if points != (ROOT / "examples/points.coil").read_text():
        raise SystemExit("examples/points.coil and the README disagree")

    directory = parent / "sketch"
    source = directory / "src/main.coil"
    source.parent.mkdir(parents=True)
    (parent / "safe-coil").symlink_to(ROOT, target_is_directory=True)
    (parent / "meta-meta-coil").symlink_to(ROOT.parent / "meta-meta-coil", target_is_directory=True)
    (directory / "Coil.toml").write_text(manifest_text)

    def exercise(good, output, bad, diagnostic):
        source.write_text(good)
        run(directory, COIL, "check")
        expect(run(directory, COIL, "run"), output)
        source.write_text(bad)
        refusal = run(directory, COIL, "check", success=False)
        if (refusal.returncode != 1 or refusal.stdout or not refusal.stderr.startswith(diagnostic.encode())
                or len(re.findall(rb"^error\[S[0-9]{4}\]: ", refusal.stderr, re.M)) != 1):
            raise SystemExit(f"expected {diagnostic!r}, got {refusal}")
        structured = run(directory, COIL, "check", "--lint-param", "safe.diagnostics=json", success=False)
        if structured.returncode != 1 or structured.stderr != refusal.stderr:
            raise SystemExit(f"JSON option changed the refusal: {structured}")
        return json.loads(structured.stdout)

    lines = points.splitlines(keepends=True)
    i = next(i for i, line in enumerate(lines) if "(println " in line)
    lines[i], lines[i + 1] = lines[i + 1], lines[i]
    point_error = exercise(points, b"(3, 4)\n", "".join(lines), conflict)
    if (point_error["code"] != "S0001" or point_error["details"]["holder"] != "p"
            or point_error["details"]["place"] != "points"
            or [n["role"] for n in point_error["related"]] != ["borrow", "use"]):
        raise SystemExit(f"unexpected borrowing error: {point_error}")
    ticket_error = exercise(ticket, b"Admit one, ticket 42\n",
                            ticket.replace("(redeem ticket)", "(.number ticket)"), unused)
    if ticket_error != ticket_json:
        raise SystemExit(f"REFERENCE.md and the ticket diagnostic disagree: {ticket_error}")
    print("README programs, diagnostic output and reference JSON passed", flush=True)


def manifest(directory, codecs):
    dependencies = f'safe = {{ path = {json.dumps(str(ROOT))} }}\n'
    if codecs:
        path = ROOT / "optional/compression"
        dependencies += f'safe-compression = {{ path = {json.dumps(str(path))} }}\n'
    (directory / "Coil.toml").write_text(
        '[package]\nname = "client"\n\n[dependencies]\n' + dependencies
        + '\n[metaprograms]\nuse = ["safe.strict"]\n')


def borrowed_results(directory):
    # The two imports export the same name and signature. Each result
    # keeps a different argument lent, even after a call to the other.
    for module, result in (("left", "x"), ("right", "y")):
        (directory / "src" / f"{module}.coil").write_text(f"""(module client.{module})
(export pick)
(import "safe.core" :as core)
(defn pick :safe/borrows "{result}" [(x (ref i64)) (y (ref i64))] (-> (ref i64)) {result})
""")
    probe = directory / "src/borrows.coil"
    for first, second in (("left", "right"), ("right", "left")):
        free = {"left": "y", "right": "x"}
        for valid in (True, False):
            write = free[second if valid else first]
            probe.write_text(f"""(module client.borrows)
(import "coil.primitive" :use [load])
(import "client.{first}" :as a)
(import "client.{second}" :as b)
(defn main [] (-> i64)
  (let [(mut x) 1 (mut y) 2]
    (let [r (a/pick x y)] (set! {free[first]} 7) (load r))
    (let [s (b/pick x y)] (set! {write} 9) (load s))))
""")
            r = run(directory, COIL, "check", probe, success=valid)
            if not valid:
                report = r.stdout + r.stderr
                if (r.returncode != 1 or b"[S0004]" not in report
                        or f"cannot assign to `{write}` while `s` holds a shared borrow".encode() not in report
                        or f"(set! {write} 9)".encode() not in report):
                    raise SystemExit(f"wrong borrowing result for {second}.pick {report!r}")
    print("qualified borrowing contracts passed in both call orders", flush=True)


def build(directory, name, mode):
    args = ["--release"] if mode == "release" else ["-O1", "--sanitize=" + mode]
    env = os.environ.copy()
    binary = directory / name
    if name != "compression":
        # Exercise real builds with *no* codec metadata, even when the
        # optional package is listed beside the base package.
        env.update(PKG_CONFIG_LIBDIR=str(directory / "empty"), PKG_CONFIG_PATH="")
    run(directory, COIL, "build", f"src/{name}.coil", *args, "-o", binary, env=env)
    if DARWIN and mode == "release" and name != "compression":
        libs = run(directory, "otool", "-L", binary).stdout
        if b"libSystem" not in libs or any(b"/lib" + lib in libs for lib in
                (b"z.", b"zstd.", b"bz2.", b"lzma.", b"lz4.")):
            raise SystemExit(f"unexpected linkage for {name}\n{libs.decode()}")
    return binary


def buffers(directory, mode):
    binary = build(directory, "buffers", mode)
    expect(run(directory, binary, data=b"run"), b"buffers ok\n")
    for command, message in TRAPS.items():
        r = run(directory, binary, data=command, success=False)
        report = r.stdout + r.stderr
        if (r.returncode != -signal.SIGABRT or b"panic: safe: " + message not in report
                or b"runtime error:" in report or b"ERROR: " in report):
            raise SystemExit(f"{command} did not take the checked failure path: "
                             f"{r.returncode}, {report!r}")
    print(f"{mode}: buffers, mixed reads and {len(TRAPS)} checked failures", flush=True)


def system(directory, mode):
    binary = build(directory, "system", mode)
    expect(run(directory, binary, "one argument"), b"system ok\n")
    print(f"{mode}: files, directory records, processes and non-tty input", flush=True)


def compression(directory, mode):
    binary = build(directory, "compression", mode)
    data = bytes(range(256)) * 1200
    (directory / "text").write_bytes(data)
    inputs = {
        "plain": data,
        "gzip": gzip.compress(data[:100]) + gzip.compress(data[100:]),
        "bzip2": bz2.compress(data),
        "xz": lzma.compress(data),
        "lz4": run(directory, "lz4", "-q", "-c", data=data).stdout,
        "zstd": run(directory, "zstd", "-q", "-c", data=data).stdout,
    }
    for name, content in inputs.items():
        if not content:
            raise SystemExit(f"no data from {name}")
        (directory / "-").write_bytes(content)
        expect(run(directory, binary, data=content), b"compression ok\n")
    print(f"{mode}: decoded from a file and stdin with {', '.join(inputs)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compression", action="store_true", help="requires the five codecs, lz4 and zstd")
    parser.add_argument("modes", nargs="*", help="default: " + " ".join(MODES))
    args = parser.parse_args()
    if any(mode not in MODES for mode in args.modes):
        parser.error(f"expected one or more of {MODES}")
    with tempfile.TemporaryDirectory(prefix="safe-readme-") as tmp:
        readme_examples(Path(tmp))
    with tempfile.TemporaryDirectory(prefix="safe-borrows-") as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        manifest(root, codecs=False)
        borrowed_results(root)
    with tempfile.TemporaryDirectory(prefix="safe-library-") as tmp:
        root = Path(tmp)
        shutil.copytree(ROOT / "tests/library", root / "src")
        (root / "empty").mkdir()
        (root / "tree" / "other").mkdir(parents=True)
        (root / "tree" / "one").write_bytes(b"hello")
        (root / "tree" / "link").symlink_to("one")
        manifest(root, codecs=False)
        # Both kinds of build need to work without pkg-config for the codecs.
        run(root, COIL, "check", "src/buffers.coil")
        if DARWIN:
            r = run(root, COIL, "check", "src/system.coil", "--target", "x86_64-apple-darwin",
                    success=False)
            if r.returncode != 1 or b"requires arm64 macOS" not in r.stdout + r.stderr:
                raise SystemExit("missing unsupported-target diagnostic")
        for mode in args.modes or MODES:
            manifest(root, codecs=False)
            buffers(root, mode)
            manifest(root, codecs=True)
            if DARWIN:
                system(root, mode)
            if args.compression:
                compression(root, mode)


if __name__ == "__main__":
    main()
