#!/usr/bin/env python3
"""Compare the same checked executables directly to independent upstream tools."""
import argparse
from contextlib import chdir
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from inputs import fingerprint
from reference import BUILD, build_info, sha
from run import canonical_output, host_info, invoke, save, time_pair, timestamp
from workloads import rows

# The first entry is the primary implementation. Also use available
# alternatives. --rivals makes the requested set explicit and mandatory.
TOOLS = {
    "grep": ("rg", "ugrep", "git-grep", "bsd-grep", "fd-files"),
    "fd": ("fd",),
    "du": ("bsd-du", "gnu-du", "dust", "diskus", "dua", "gdu-go"),
    "jq": ("jq", "jaq"),
    "awk": ("awk", "one-true-awk", "mawk", "gawk", "goawk", "frawk"),
}
RIVALS = {name: tool for tool, names in TOOLS.items() for name in names}
SYSTEM = {"awk": "/usr/bin/awk", "bsd-du": "/usr/bin/du", "gnu-du": "gdu",
          "git-grep": "/usr/bin/git", "bsd-grep": "/usr/bin/grep"}


def locate(directory, name):
    if name == "fd-files":
        return locate(directory, "fd")
    if name in SYSTEM:
        found = shutil.which(SYSTEM[name])
        return Path(found) if found else None
    path = directory / ("awk/bin" if RIVALS[name] == "awk" else "bin") / name
    if path.is_file() and os.access(path, os.X_OK):
        return path
    found = shutil.which(name)
    return Path(found) if found else None


def describe(name, path):
    if name == "bsd-du":
        return "macOS " + host_info()["os"]
    flag = {"awk": "-version", "one-true-awk": "-version", "mawk": "-Wversion"}.get(name, "--version")
    result = subprocess.run([path, flag], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=15, check=True)
    version = (result.stdout or result.stderr).splitlines()[0].strip()
    if name == "gnu-du" and "GNU coreutils" not in version:
        raise ValueError(f"expected GNU du, found {version}")
    return version


def commands(row, name):
    """Return a Coil/reference command pair or None for an unavailable operation."""
    # The additional comparisons in bgrep's four-rival chart. The
    # generated source tree is not a Git checkout and has no symlinks.
    if name == "git-grep":
        if row.id != "grep.03":
            return None
        return row, replace(row, args=["grep", "--no-index", "-E", row.args[0], "--", "."],
                            comparison="relative-paths")
    if name == "bsd-grep":
        return (row, replace(row, args=["-r", *row.args])) if row.id == "grep.00" else None
    if name == "fd-files":
        return (row, replace(row, args=["-t", "f", "", "."])) if row.id == "grep.04" else None
    if name == "frawk" and row.id in {"awk.02", "awk.07", "awk.20"}:
        # This parser requires an explicit terminator after an unbraced
        # loop body before "}". Use the same spelling in both interpreters.
        program, data = row.args
        common = replace(row, args=[program.replace(" }", "; }"), data])
        return common, common
    if name == "fd":
        # Even with one worker, fd's traversal order differs.
        return replace(row, comparison="lines"), replace(row, comparison="lines")
    if name == "ugrep":
        if row.comparison == "lines":
            args = ["-r", *row.args]
            if row.id == "grep.02":
                args.insert(1, "--min-count=1")
            if row.id == "grep.04":
                args = ["-r", "-l", "--match", "."]
            if row.id == "grep.05":
                args.insert(1, "-P")
            return row, replace(row, args=args, comparison="relative-paths")
        if row.args[0] != "-j1":
            raise ValueError("single-file grep workloads require one worker")
        return row, replace(row, args=["-J1", "-h", *row.args[1:]])
    if row.tool != "du":
        return row, row
    # None of these tools print the same ranked report. Compare the
    # displayed total for --no-tui and require exact bytes for --json.
    summaries = {"bsd-du": (["-sk", "."], "kib"), "gnu-du": (["-s", "."], "kib"),
                 "diskus": (["."], "diskus"), "dust": (["-d", "0", "-cP", "-o", "b", "."], "dust"),
                 "gdu-go": (["-npcs", "--no-prefix", "."], "gdu-go"),
                 "dua": (["aggregate", "-f", "bytes", "."], "dua")}
    args, mode = summaries[name]
    if row.id == "du.00":
        return (replace(row, comparison="scan-human"),
                replace(row, args=args, comparison="rounded-" + mode))
    if row.id == "du.01":
        return (replace(row, comparison="scan-bytes"),
                replace(row, args=args, comparison=mode))
    if name == "bsd-du":
        if row.id == "du.03":
            return replace(row, comparison="kib"), replace(row, comparison="blocks")
        if row.id == "du.05":
            return None  # -b is not a BSD du option.
        return row, row
    if name == "gnu-du":
        return (row, row) if row.id in {"du.02", "du.03", "du.04", "du.05"} else None
    if row.id == "du.05" and name == "diskus":
        return (replace(row, comparison="apparent"),
                replace(row, args=["-b", "."], comparison="diskus"))
    if row.id != "du.02":
        return None
    return replace(row, comparison="kib"), replace(row, args=args, comparison=mode)


def normalize(data, mode):
    """Normalization runs only on the untimed proof, never on timed stdout."""
    if mode in {"exact", "lines", "scan"}:
        return canonical_output(data, mode)
    if mode == "relative-paths":
        if not data.endswith(b"\n"):
            raise ValueError("truncated result line")
        prefixed = b"".join(b"./" + line + b"\n" for line in data[:-1].split(b"\n"))
        return canonical_output(prefixed, "lines")
    if mode == "scan-bytes":
        report = json.loads(data)
        if report["error_count"] or report["total_bytes"] != report["disk_bytes"]:
            raise ValueError("disk accounting failed")
        return str(report["total_bytes"]).encode()
    if mode == "scan-human":
        match = re.fullmatch(rb"cdu: \.  total=([\d.]+) ([KMGTPE])iB .* errors=0 scan=\d+ms",
                             data.split(b"\n", 1)[0])
        if not match:
            raise ValueError("unrecognized summary")
        return b"".join(match.groups())
    if mode.startswith("rounded-"):
        count = int(normalize(data, mode.removeprefix("rounded-")))
        for power, unit in enumerate("KMGTPE", 1):
            scale = 1024 ** power
            if scale <= count < scale * 1024:
                tenths = (10 * count + scale // 2) // scale
                return f"{tenths // 10}.{tenths % 10}{unit}".encode()
        raise ValueError("expected at least one KiB in the generated disk workload")
    if mode == "dua":
        # With "." dua emits one line per top-level entry and a final sum.
        lines = data.splitlines()
        values = [re.fullmatch(rb"\s*(\d+) b (.+)", line) for line in lines]
        if not values or not all(values) or values[-1][2] != b"total":
            raise ValueError("missing dua total")
        if sum(int(v[1]) for v in values[:-1]) != int(values[-1][1]):
            raise ValueError("dua totals do not add up")
        return values[-1][1]
    patterns = {
        "blocks": (rb"(\d+)\s+\.\n", 512),
        "kib": (rb"(\d+)\s+\.\n", 1024),
        "apparent": (rb"(\d+)\s+\.\n", 1),
        "dust": (rb"\s*(\d+)B [^\n]+100%\s*", 1),
        "gdu-go": (rb"\s*(\d+)\s+usage\n", 1),
        "diskus": (rb"(\d+)\n", 1),
    }
    pattern, scale = patterns[mode]
    match = re.fullmatch(pattern, data)
    if match is None:
        raise ValueError(f"unrecognized {mode} result: {data[:150]!r}")
    return str(int(match[1]) * scale).encode()


def compare(row, other, name, programs, env, args):
    result = dict(id=row.id, rival=name, title=row.title, cwd=str(row.cwd.relative_to(args.corpus)),
                  args=row.args, upstream_args=other.args, comparison=row.comparison,
                  upstream_comparison=other.comparison, sink=row.sink(args.sink))
    with chdir(row.cwd):
        proof = {"coil": invoke(row, programs["coil"], env, "pipe", check=True, normalize=normalize)}
        result["stdout"] = proof
        try:
            proof["upstream"] = invoke(other, programs["upstream"], env, "pipe", check=True,
                                       normalize=normalize)
        except (ValueError, TimeoutError) as err:
            result["error"] = str(err).replace(str(args.upstream), "<upstream>")
            result["match"] = False
            return result
        result["match"] = proof["coil"]["canonical"] == proof["upstream"]["canonical"]
        if result["match"] and not args.verify_only:
            result.update(time_pair(row, other, programs, "upstream", proof, env, args))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bin", type=Path, default=BUILD / "release")
    p.add_argument("--upstream", type=Path, default=BUILD / "upstream")
    p.add_argument("--corpus", type=Path, default=BUILD / "corpus")
    p.add_argument("--output", type=Path)
    p.add_argument("--rounds", type=int, default=10)
    p.add_argument("--warmups", type=int, default=2)
    p.add_argument("--sink", choices=["site", "pipe", "null"], default="site")
    p.add_argument("--tools", choices=list(TOOLS), nargs="+")
    p.add_argument("--rivals", choices=list(RIVALS), nargs="+")
    p.add_argument("--rows", nargs="+")
    p.add_argument("--verify-only", action="store_true")
    p.add_argument("--list", action="store_true")
    args = p.parse_args()
    if args.rounds < 1 or args.warmups < 0:
        p.error("use at least one round and nonnegative warmups")
    args.corpus = args.corpus.resolve()
    args.upstream = args.upstream.resolve()
    args.bin = args.bin.resolve()
    suite = [row for row in rows(args.corpus)
             if (not args.tools or row.tool in args.tools) and (not args.rows or row.id in args.rows)
             and (not args.rivals or any(RIVALS[n] == row.tool for n in args.rivals))]
    if not suite or (args.rows and set(args.rows) - {r.id for r in suite}):
        p.error("unknown, empty or filtered-out workload selection")
    executables, versions, absent, tasks = {}, {}, [], []
    for tool in dict.fromkeys(row.tool for row in suite):
        key = "c" + tool
        executables[key] = args.bin / key
        for name in TOOLS[tool]:
            if args.rivals and name not in args.rivals:
                continue
            binary = locate(args.upstream, name)
            if not binary:
                if args.rivals or name == TOOLS[tool][0]:
                    p.error(f"missing upstream tool {name}")
                absent.append(name)
                continue
            executables[name] = binary
            for row in suite:
                if row.tool != tool:
                    continue
                pair = commands(row, name)
                if pair:
                    tasks.append((name, *pair))

    if not tasks or (args.rivals and set(args.rivals) - {name for name, _, _ in tasks}):
        p.error("no comparable workloads for at least one requested rival")
    if absent:
        print("Optional tools absent:", ", ".join(absent))
    if args.list:
        for name, row, other in tasks:
            print(row.id, name, row.args, other.args, row.comparison, other.comparison)
        return 0

    for name, path in executables.items():
        version = describe(name, path) if name in RIVALS else "Safe Coil"
        versions[name] = dict(version=version, bytes=path.stat().st_size, sha256=sha(path))
        if name not in RIVALS:
            versions[name]["build"] = build_info(path)
        print(name, version, flush=True)
    start = timestamp()
    output = args.output or BUILD / "results" / ("upstream-" + start.replace(":", "") + ".json")
    data = dict(start=start, host=host_info(), tools=versions, absent=absent, sink=args.sink,
                verify_only=args.verify_only, rounds=args.rounds, warmups=args.warmups,
                planned=[[name, row.id] for name, row, _ in tasks],
                corpus=fingerprint(args.corpus, suite), results=[])
    with tempfile.TemporaryDirectory() as home:
        env = {"HOME": home, "XDG_CONFIG_HOME": home, "LC_ALL": "C", "TZ": "UTC",
               "PATH": "/usr/bin:/bin"}
        for name, row, other in tasks:
            programs = {"coil": executables["c" + row.tool], "upstream": executables[name]}
            # rg uses an external decoder for -z. Keep its lookup available
            # to both processes and include the launch time in every pair.
            if row.tool == "grep" and "-z" in row.args:
                decoder = shutil.which("zstd")
                if not decoder:
                    p.error("zstd is needed for the upstream -z run")
                data["zstd"] = dict(sha256=sha(Path(decoder)), version=describe("zstd", decoder))
                active = {**env, "PATH": str(Path(decoder).parent) + ":" + env["PATH"]}
            else:
                active = env
            print(f"{name:13} {row.id:8} {row.title:32}", end=" ", flush=True)
            result = compare(row, other, name, programs, active, args)
            data["results"].append(result)
            save(data, output)
            if not result["match"]:
                print("UNEQUAL, not timed", result.get("error", ""), flush=True)
            elif args.verify_only:
                print("matched", flush=True)
            else:
                print(f"{result['upstream_ms']:8.3f} vs Coil {result['coil_ms']:8.3f} ms  "
                      f"{result['speedup']:.3f}x  {result['paired_wins']}/{args.rounds}", flush=True)

    if fingerprint(args.corpus, suite) != data["corpus"]:
        raise ValueError("benchmark inputs changed during the run")
    for key, program in executables.items():
        if sha(program) != versions[key]["sha256"]:
            raise ValueError(f"program changed during run: {key}")
    data["end"] = timestamp()
    save(data, output)
    for name in dict.fromkeys(name for name, _, _ in tasks):
        group = [r for r in data["results"] if r["rival"] == name]
        matched = [r for r in group if r["match"]]
        note = ""
        if matched and not args.verify_only:
            speed = [r["speedup"] for r in matched]
            geo = math.exp(sum(map(math.log, speed)) / len(speed))
            note = f", Coil faster on {sum(x > 1 for x in speed)}/{len(speed)}, {geo:.3f}x geometric mean"
        print(f"{name}: {len(matched)}/{len(group)} matched{note}")
    print(output)
    return int(any(not r["match"] for r in data["results"]))


if __name__ == "__main__":
    raise SystemExit(main())
