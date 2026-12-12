#!/usr/bin/env python3
"""Validate both complete runs and derive the tables from the recorded samples."""
import argparse
import datetime
import json
import math
from pathlib import Path
import re
from statistics import geometric_mean

from reference import HERE, PINS, sha, source_hash
from run import summarize
from upstream import RIVALS, TOOLS, commands
from workloads import rows


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(text):
    return bool(re.fullmatch("[0-9a-f]{64}", text))


def expected(root, rival):
    for tool in PINS:
        group = [row for row in rows(root) if row.tool == tool]
        if rival == "blood":
            for row in group:
                yield None, row, row
        else:
            for name in TOOLS[tool]:
                for row in group:
                    pair = commands(row, name)
                    if pair:
                        yield name, *pair


def verify_row(record, name, row, other, data, root):
    op = "upstream" if name else "blood"
    key = f"{name or op} {row.id}"
    fields = dict(id=row.id, args=row.args, title=row.title, cwd=str(row.cwd.relative_to(root)),
                  comparison=row.comparison, sink=row.sink(data["sink"]))
    if name:
        fields.update(rival=name, upstream_args=other.args, upstream_comparison=other.comparison)
    for k, v in fields.items():
        require(record[k] == v, f"{key} changed {k}")

    proof = record["stdout"]
    for role, info in proof.items():
        require(info["size"] > 0 and digest(info["sha256"]) and digest(info["canonical"]),
                f"{key} invalid output hash")
        if (row if role == "coil" else other).comparison == "exact":
            require(info["sha256"] == info["canonical"], f"{key} unexpected normalization")
    match = op in proof and proof["coil"]["canonical"] == proof[op]["canonical"]
    if name:
        require(match == record["match"], f"{key} wrong equality flag")
        if not match:
            require(op in proof or record.get("error"), f"{key} no evidence for exclusion")
            require("samples" not in record and "speedup" not in record, f"{key} timed despite mismatch")
            return
    require(match, f"{key} output mismatch")
    if not name and row.tool == "grep" and row.comparison == "lines":
        ordered = record["sorted_stdout"]
        require(ordered["size"] == proof["blood"]["size"] and digest(ordered["sha256"])
                and ordered["sha256"] == ordered["canonical"], f"{key} ordered proof missing")
    if not name and row.id == "du.02":
        require(record["system_du_kib"] > 0, f"{key} system du check missing")

    samples = record["samples"]
    require(len(samples) == data["rounds"], f"{key} sample count")
    for i, sample in enumerate(samples):
        require(sample["first"] == ("coil" if i % 2 else op), f"{key} unbalanced order")
        for role, workload in (("coil", row), (op, other)):
            s = sample[role]
            require(s["ns"] > 0 and s["user_us"] >= 0 and s["system_us"] >= 0,
                    f"{key} bad clock values")
            if record["sink"] == "pipe" and workload.comparison not in ("scan", "scan-human", "scan-bytes"):
                require(s["bytes"] == proof[role]["size"], f"{key} changed output length")
    for k, v in summarize(samples, op).items():
        require(record[k] == v, f"{key} statistic {k} disagrees with samples")


def verify(data, op):
    require(not data["verify_only"] and not data.get("absent"), f"{op} incomplete run")
    start, end = [datetime.datetime.fromisoformat(data[k]) for k in ("start", "end")]
    require(start < end, f"{op} missing time bounds")
    require(data["rounds"] >= 6 and data["rounds"] % 2 == 0 and data["warmups"] >= 1,
            f"{op} report needs balanced samples, warmups and confidence intervals")
    root = Path("corpus").resolve()
    plan = list(expected(root, op))
    ids = [[name, row.id] if name else row.id for name, row, _ in plan]
    require(data["planned"] == ids, f"{op} workload selection differs")
    for spec, record in zip(plan, data["results"], strict=True):
        verify_row(record, *spec, data, root)


def verify_inputs(blood, upstream, current):
    for key in ("host", "corpus", "sink"):
        require(blood[key] == upstream[key], f"different {key}")
    require(blood["sink"] == "site", "tables describe the default output destinations")
    require(set(blood["tools"]) == set(PINS), "missing Blood executable")
    require(set(upstream["tools"]) == set(RIVALS) | {"c" + t for t in PINS}, "missing upstream tools")
    for k, item in upstream["tools"].items():
        require(digest(item["sha256"]) and item["bytes"] > 0 and item["version"], f"invalid {k} binary")
    for tool, (version, _, binary) in PINS.items():
        b, c = blood["tools"][tool], upstream["tools"]["c" + tool]
        require((b["blood_sha256"], b["blood_version"]) == (binary, version), f"wrong b{tool}")
        require(c["sha256"] == b["coil_sha256"] and c["bytes"] == b["coil_bytes"], f"changed c{tool}")
        build = b["build"]
        require(build and build == c["build"] and build["sha256"] == c["sha256"]
                and build["sanitize"] is None, f"c{tool} missing release build record")
        for k in ("compiler", "compiler_sha256", "sources_sha256"):
            require(build[k] == blood["tools"]["grep"]["build"][k], f"c{tool} different {k}")
    if current:
        require(source_hash() == build["sources_sha256"], "Coil packages have changed since measurement")
        for name, hash_ in blood["corpus"]["generators"].items():
            require(sha(HERE / name) == hash_, f"generator changed since measurement: {name}")


def summary(label, other, group):
    paired = [r for r in group if r.get("match", True)]
    if not paired:
        return f"| {label} | {other} | 0/{len(group)} | — | — | — | — |"
    ratios = [r["speedup"] for r in paired]
    wins = sum(x > 1 for x in ratios)
    clear = sum(r["bootstrap95"][0] > 1 for r in paired)
    n = len(paired)
    return (f"| {label} | {other} | {n}/{len(group)} | {wins}/{n} | {clear}/{n} | "
            f"{geometric_mean(ratios):.3f}× | {min(ratios):.3f}× |")


def detail(title, rows_, key, rounds):
    yield "<details>"
    yield f"<summary>{title}</summary>"
    yield ""
    yield "| Workload | Operation | Coil ms | Reference ms | Ratio | Paired 95% interval | Faster pairs |"
    yield "| --- | --- | ---: | ---: | ---: | ---: | ---: |"
    for r in rows_:
        line = f'| {r["id"]} | {r["title"]} |'
        if not r.get("match", True):
            yield line + " — | — | excluded | — | — |"
            continue
        lo, hi = r["bootstrap95"]
        yield (line + f' {r["coil_ms"]:.3f} | {r[key + "_ms"]:.3f} | {r["speedup"]:.3f}× | '
               f'{lo:.3f}–{hi:.3f} | {r["paired_wins"]}/{rounds} |')
    yield ""
    yield "</details>"
    yield ""


def render(blood, upstream):
    yield "# Safe Coil measurements"
    yield ""
    b, u = blood["results"], upstream["results"]
    host = blood["host"]
    yield (f'{host["cpu"]}, {host["cores"]} logical CPUs, macOS {host["os"]} '
           f'({host["arch"]}). {blood["tools"]["grep"]["build"]["compiler"]}. '
           f'Python {host["python"]}.')
    yield ""
    yield (f'Blood ran from {blood["start"]} to {blood["end"]} with {blood["warmups"]} warmup '
           f'pairs and {blood["rounds"]} timed pairs per workload. The upstream comparison ran '
           f'from {upstream["start"]} to {upstream["end"]} with {upstream["warmups"]} warmup '
           f'pairs and {upstream["rounds"]} timed pairs.')
    yield ""
    yield ("Both runs used the same five checked executables and generated inputs. Each pair "
           "ran both commands as separate processes, alternating the order. Warm-cache elapsed "
           "time includes startup, parsing, computation and output. The search commands wrote "
           "to a drained pipe. The others wrote to /dev/null after a separate full output check.")
    yield ""
    yield ("**Ratio** is the reference median divided by the Safe Coil median. Above 1 favors "
           "Coil. **Faster** counts lower Coil medians, comparing the unrounded times. "
           "**Above 1** counts ratios whose entire paired 95% bootstrap interval is above 1. "
           "An interval crossing 1 leaves the ordering uncertain. The intervals describe these "
           "samples on this machine. They have no adjustment for multiple comparisons. "
           "The geometric mean gives each matched row equal weight. Excluded cases have no timing.")
    yield ""
    header = "| Coil | Reference | Matched | Faster | Above 1 | Geometric mean | Minimum |"
    sep = "| --- | --- | ---: | ---: | ---: | ---: | ---: |"
    yield "## Against Blood"
    yield ""
    yield header
    yield sep
    for t, (version, _, _) in PINS.items():
        group = [r for r in b if r["id"].startswith(t + ".")]
        yield summary("c" + t, f"b{t} {version}", group)
    yield summary("All", "Blood", b)
    yield ""
    near = [r["id"] for r in b if r["bootstrap95"][0] <= 1 <= r["bootstrap95"][1]]
    if near:
        yield "Blood comparisons whose intervals include 1 are " + ", ".join(near) + "."
        yield ""
    yield "## Against the upstream tools"
    yield ""
    yield header
    yield sep
    for name, tool in RIVALS.items():
        yield summary("c" + tool, name, [r for r in u if r["rival"] == name])
    yield summary("All", "Upstream", u)
    yield ""
    yield ("The upstream total counts tool–workload pairs. Each AWK program appears six "
           "times. For disk usage, ranked reports are compared on the total only. "
           "The ugrep file listing uses a match-all file search and therefore reads files. "
           "See the notes on [search](../upstream_search.md), [disk usage](../upstream_du.md), "
           "[JSON](../upstream_jq.md) and [AWK](../upstream_awk.md) for versions, "
           "equivalent flags, exclusions and differences in work.")
    yield ""
    excluded = [r for r in u if not r["match"]]
    if excluded:
        yield "### Excluded upstream results"
        yield ""
        yield "| Tool | Workload | Operation | Reason |"
        yield "| --- | --- | --- | --- |"
        for r in excluded:
            reason = "Different output"
            if "error" in r:
                reason = "Command failed or output could not be parsed"
            elif r["comparison"] == "exact":
                c, o = (r["stdout"][side].get("text") for side in ("coil", "upstream"))
                if c and o:
                    reason = f"Coil {c.strip().replace(chr(9), ' ')} vs {o.strip().replace(chr(9), ' ')}"
            yield f'| {r["rival"]} | {r["id"]} | {r["title"]} | {reason} |'
        yield ""
    yield "## Individual measurements"
    yield ""
    yield ("Each table shows paired wins as well as medians. The [Blood](blood.json) and "
           "[upstream](upstream.json) files include every sample, CPU times, output digests, "
           "argument vectors, input fingerprints, tool versions and executable hashes. "
           "See [the method](../README.md) for reproduction commands and limits.")
    yield ""
    for tool in PINS:
        group = [r for r in b if r["id"].startswith(tool + ".")]
        yield from detail(f"c{tool} vs b{tool}", group, "blood", blood["rounds"])
        for name in TOOLS[tool]:
            group = [r for r in u if r["rival"] == name]
            yield from detail(f"c{tool} vs {name}", group, "upstream", upstream["rounds"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory containing complete blood.json and upstream.json runs")
    parser.add_argument("--write", action="store_true", help="regenerate the Markdown alongside both JSON files")
    parser.add_argument("--current", action="store_true", help="also compare this checkout's source digests")
    args = parser.parse_args()
    blood, upstream = [json.loads((args.directory / (key + ".json")).read_text())
                       for key in ("blood", "upstream")]
    verify(blood, "blood")
    verify(upstream, "upstream")
    verify_inputs(blood, upstream, args.current)
    doc = "\n".join(render(blood, upstream)).rstrip() + "\n"
    output = args.directory / "README.md"
    if args.write:
        output.write_text(doc)
    else:
        require(output.read_text() == doc, "run report.py --write to update the tables")
    print(f"Verified {len(blood['results'])} Blood and {len(upstream['results'])} upstream rows")


if __name__ == "__main__":
    main()
