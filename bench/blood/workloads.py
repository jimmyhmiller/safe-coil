"""The complete argument vectors, working directories and equality rules."""
from dataclasses import dataclass
from pathlib import Path

import awkdata
import grepdata


@dataclass(frozen=True)
class Row:
    id: str
    title: str
    args: list[str]
    cwd: Path
    comparison: str = "exact"

    @property
    def tool(self):
        return self.id.split(".")[0]

    def sink(self, mode):
        # bgrep documents early exit on /dev/null for some rivals. bawk
        # describes its chart as /dev/null and its quick demo as piped.
        if mode == "site":
            return "pipe" if self.tool == "grep" else "null"
        return mode


def rows(root: Path):
    for i, (name, args) in enumerate(grepdata.workloads(root)):
        where = Path(args[-1])
        if i < 10:
            # Directory walks stream in worker-dependent order.
            yield Row(f"grep.{i:02}", name, [*args[:-1], "."], where, "lines")
        else:
            yield Row(f"grep.{i:02}", name, [*args[:-1], where.name], root)

    find = [
        ("default", ["", "."]),
        ("unrestricted", ["-u", "", "."]),
        ("extension", ["-H", "-I", "-e", "jpg", "", "."]),
        ("symlinks", ["-H", "-I", "-t", "l", "", "."]),
        ("regex", [r"[0-9]\.rs$", "."]),
        ("empty files", ["-t", "f", "-t", "e", "", "."]),
    ]
    for i, (name, args) in enumerate(find):
        yield Row(f"fd.{i:02}", name, args, root / "find", "lines")
    for i, (name, args) in enumerate(find[:4], len(find)):
        yield Row(f"fd.{i:02}", name + " (serial)", ["-j", "1", *args],
                  root / "find/serial")

    for i, option in enumerate(["--no-tui", "--json", "-sk", "-s", "-sh", "-sb"]):
        yield Row(f"du.{i:02}", option, [option, "."], root / "usage",
                  "scan" if i < 2 else "exact")

    queries = [
        ("project", "-r", ".user.name"),
        ("sorted projection", "-Sr", ".user.name"),
        ("select and project", "-c", "select(.status >= 400) | {id: .user.id, path, ms}"),
        ("reformat", "-c", "."),
        ("from_entries", "-c", "from_entries"),
        ("slurp length", "-s", "length"),
        ("filtered count", "-s", "map(select(.status >= 400)) | length"),
        ("first ID", "-s", ".[0].id"),
        ("last ID", "-s", "reverse | .[0].id"),
        ("update", "-c", ".ms |= .+1"),
        ("group counts", "-sc", "group_by(.status) | map({status: .[0].status, count:length})"),
        ("group_by", "-sc", "group_by(.status)"),
        ("reverse", "-sc", "reverse"),
    ]
    for i, (name, mode, query) in enumerate(queries):
        data = "entries.json" if query == "from_entries" else "access.ndjson"
        yield Row(f"jq.{i:02}", name, [mode, query, data], root)

    small = awkdata.workloads(Path("."))
    large = [(name + " (1.13 GB)", args) for name, args in awkdata.large_workloads(Path("."))]
    for i, (name, args) in enumerate(small + large):
        unordered = name.removesuffix(" (1.13 GB)") in awkdata.UNORDERED
        yield Row(f"awk.{i:02}", name, args, root, "lines" if unordered else "exact")
