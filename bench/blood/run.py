#!/usr/bin/env python3
"""Check complete stdout first, then time interleaved whole processes."""
import argparse
from contextlib import chdir, contextmanager
from dataclasses import replace
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import resource
import signal
from statistics import median
import subprocess
import tempfile
import time

from inputs import fingerprint
from reference import BUILD, PINS, build_info, sha, verify
from workloads import rows


def timestamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def canonical_output(data, comparison):
    if comparison == "lines":
        if not data.endswith(b"\n"):
            raise ValueError("truncated output")
        # Only LF is a record delimiter. Keep duplicates, blank lines, CR, etc.
        return b"\n".join(sorted(data[:-1].split(b"\n"))) + b"\n"
    if comparison == "scan":
        data = re.sub(rb"^[cb]du: ", b"du: ", data, count=1)
        data, n = re.subn(rb'("scan_ms":| scan=)\d+', rb'\g<1>0', data, count=1)
        if n != 1:
            raise ValueError("missing scan time")
        return data
    if comparison == "exact":
        return data
    raise ValueError(comparison)


@contextmanager
def deadline(seconds, description):
    def expired(*_):
        raise TimeoutError(description)
    old = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def invoke(row, program, env, sink, *, check=False, normalize=canonical_output):
    capture = check or sink == "pipe"
    stdout = subprocess.PIPE if capture else subprocess.DEVNULL
    payload = bytearray()
    raw = hashlib.sha256()
    count = 0
    with tempfile.TemporaryFile() as err, deadline(180, f"{program} {row.id}"):
        command = [str(program), *row.args]
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        start = time.perf_counter_ns()
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, env=env,
                              stdout=stdout, stderr=err) as proc:
            try:
                if capture:
                    while chunk := os.read(proc.stdout.fileno(), 256 * 1024):
                        count += len(chunk)
                        if check:
                            raw.update(chunk)
                            if row.comparison != "exact" or count <= 128:
                                payload.extend(chunk)
                status = proc.wait()
            except BaseException:
                proc.kill()
                raise
        elapsed = time.perf_counter_ns() - start
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        err.seek(0)
        error = err.read(1500)
        if status or error or (capture and not count):
            raise ValueError(f"{row.id} {program.name}: status {status}, "
                             f"{count} stdout bytes, stderr {error!r}")
    if check:
        equivalent = raw.hexdigest()
        if row.comparison != "exact":
            equivalent = hashlib.sha256(normalize(payload, row.comparison)).hexdigest()
        proof = dict(size=count, sha256=raw.hexdigest(), canonical=equivalent)
        if count <= 128:
            proof["text"] = payload.decode("utf-8", errors="backslashreplace")
        return proof
    return dict(ns=elapsed, user_us=round(1e6 * (after.ru_utime - before.ru_utime)),
                system_us=round(1e6 * (after.ru_stime - before.ru_stime)), bytes=count if capture else None)


def summarize(samples, rival="blood"):
    other = [s[rival]["ns"] for s in samples]
    coil = [s["coil"]["ns"] for s in samples]
    result = {rival + "_ms": median(other) / 1e6, "coil_ms": median(coil) / 1e6,
              "speedup": median(other) / median(coil),
              "paired_wins": sum(b > c for b, c in zip(other, coil))}
    if len(samples) >= 6:
        # Resample whole pairs. This is a descriptive interval over these
        # samples, not a generalization to other machines or inputs.
        rand = random.Random(7)
        ratios = []
        for _ in range(2000):
            idx = rand.choices(range(len(samples)), k=len(samples))
            ratios.append(median(other[i] for i in idx) / median(coil[i] for i in idx))
        ratios.sort()
        result["bootstrap95"] = [ratios[49], ratios[1949]]
    return result


def measure(row, programs, env, args):
    sink = row.sink(args.sink)
    info = dict(id=row.id, title=row.title, cwd=str(row.cwd.relative_to(args.corpus)),
                args=row.args, comparison=row.comparison, sink=sink)
    with chdir(row.cwd):
        proof = {k: invoke(row, p, env, "pipe", check=True) for k, p in programs.items()}
        if proof["blood"]["canonical"] != proof["coil"]["canonical"]:
            raise ValueError(f"{row.id} output mismatch: {proof}")
        info["stdout"] = proof
        if row.tool == "grep" and row.comparison == "lines":
            # Also compare the full byte streams with deterministic path
            # ordering. Sorting the ordinary worker output could otherwise
            # hide reordered matches within a file.
            ordered = replace(row, args=["--sort", "path", *row.args], comparison="exact")
            sorted_proof = {k: invoke(ordered, p, env, "pipe", check=True)
                            for k, p in programs.items()}
            if sorted_proof["blood"] != sorted_proof["coil"]:
                raise ValueError(f"{row.id} ordered output mismatch: {sorted_proof}")
            if sorted_proof["blood"]["size"] != proof["blood"]["size"]:
                raise ValueError(f"{row.id} ordered output size changed")
            info["sorted_stdout"] = sorted_proof["blood"]
        if row.id == "du.02":
            system = subprocess.check_output(["/usr/bin/du", "-sk", "."], env=env)
            # The system utility can use a different field separator.
            kib = int(system.split()[0])
            for p in programs.values():
                n = int(subprocess.check_output([p, *row.args], env=env).split()[0])
                if n != kib:
                    raise ValueError(f"{p} {n} KiB, system du reports {kib} KiB")
            info["system_du_kib"] = kib
        if not args.verify_only:
            info.update(time_pair(row, row, programs, "blood", proof, env, args))
    return info


def time_pair(coil_row, other_row, programs, rival, proof, env, args):
    """Alternate AB and BA. Both programs get the same I/O and environment."""
    if proof[rival]["canonical"] != proof["coil"]["canonical"]:
        raise ValueError("refusing to time different outputs")
    sink = coil_row.sink(args.sink)
    samples = []
    for i in range(-args.warmups, args.rounds):
        order = (rival, "coil") if i % 2 == 0 else ("coil", rival)
        sample = dict(first=order[0])
        for k in order:
            row = coil_row if k == "coil" else other_row
            sample[k] = invoke(row, programs[k], env, sink)
            if (sink == "pipe" and row.comparison not in ("scan", "scan-human", "scan-bytes")
                    and sample[k]["bytes"] != proof[k]["size"]):
                raise ValueError(f"{row.id} {k} emitted a different byte count while timing")
        if i >= 0:
            samples.append(sample)
    return dict(samples=samples, **summarize(samples, rival))


def save(data, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        json.dump(data, file, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        file.write("\n")
    os.replace(file.name, path)


def report(data):
    for tool in data["tools"]:
        group = [x for x in data["results"] if x["id"].startswith(tool + ".")]
        if not group:
            continue
        if data["verify_only"]:
            print(f"c{tool}: {len(group)} outputs match")
            continue
        ratios = [x["speedup"] for x in group]
        geo = math.exp(sum(map(math.log, ratios)) / len(ratios))
        wins = sum(r > 1 for r in ratios)
        print(f"c{tool}: {wins}/{len(group)} faster, {geo:.3f}x geometric mean, "
              f"{min(ratios):.3f}x minimum")


def host_info():
    return dict(os=platform.mac_ver()[0], arch=platform.machine(), cores=os.cpu_count(),
                cpu=subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip(),
                python=platform.python_version())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=BUILD / "release")
    parser.add_argument("--reference", type=Path, default=BUILD / "reference")
    parser.add_argument("--corpus", type=Path, default=BUILD / "corpus")
    parser.add_argument("--output", type=Path, help="JSON evidence file (default under build/blood/results)")
    parser.add_argument("--rounds", type=int, default=10, help="timed pairs per row")
    parser.add_argument("--warmups", type=int, default=2, help="untimed pairs after checking the output")
    parser.add_argument("--tools", choices=list(PINS), nargs="+")
    parser.add_argument("--rows", nargs="+", help="individual workload IDs")
    parser.add_argument("--sink", choices=["site", "pipe", "null"], default="site")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.rounds < 1 or args.warmups < 0:
        parser.error("use at least one round and nonnegative warmups")
    args.corpus = args.corpus.resolve()
    suite = [row for row in rows(args.corpus)
             if (not args.tools or row.tool in args.tools) and (not args.rows or row.id in args.rows)]
    if args.rows and (missing := set(args.rows) - {r.id for r in suite}):
        parser.error("unknown or filtered out: " + ", ".join(sorted(missing)))
    if args.list:
        for r in suite:
            print(r.id, r.title, r.cwd.relative_to(args.corpus), r.args, r.comparison, r.sink(args.sink))
        return

    start = timestamp()
    target = args.output or BUILD / "results" / (start.replace(":", "") + ".json")
    binaries = {}
    versions = {}
    for tool in dict.fromkeys(r.tool for r in suite):
        blood = verify(args.reference.resolve(), tool)
        coil = args.bin.resolve() / ("c" + tool)
        binaries[tool] = {"blood": blood, "coil": coil}
        versions[tool] = dict(build=build_info(coil), blood_version=PINS[tool][0],
                              blood_sha256=sha(blood), coil_sha256=sha(coil),
                              blood_bytes=blood.stat().st_size, coil_bytes=coil.stat().st_size)
    data = dict(start=start, host=host_info(), tools=versions, sink=args.sink, verify_only=args.verify_only,
                rounds=args.rounds, warmups=args.warmups, planned=[r.id for r in suite], results=[])
    data["corpus"] = fingerprint(args.corpus, suite)
    with tempfile.TemporaryDirectory() as home:
        env = {"HOME": home, "XDG_CONFIG_HOME": home, "PATH": "/usr/bin:/bin", "LC_ALL": "C", "TZ": "UTC"}
        for row in suite:
            print(f"{row.id:8} {row.title:32}", flush=True, end=" ")
            result = measure(row, binaries[row.tool], env, args)
            data["results"].append(result)
            save(data, target)
            if args.verify_only:
                print(f"matched {result['stdout']['coil']['size']:,} bytes", flush=True)
            else:
                print(f"Blood {result['blood_ms']:8.3f}   Coil {result['coil_ms']:8.3f} ms  "
                      f"{result['speedup']:.3f}x   {result['paired_wins']}/{args.rounds}", flush=True)
    for tool, pair in binaries.items():
        for name, binary in pair.items():
            if sha(binary) != versions[tool][name + "_sha256"]:
                raise ValueError(f"executable changed during run: {binary}")
    if fingerprint(args.corpus, suite) != data["corpus"]:
        raise ValueError("benchmark inputs changed during the run")
    data["end"] = timestamp()
    save(data, target)
    report(data)
    print(target)


if __name__ == "__main__":
    main()
