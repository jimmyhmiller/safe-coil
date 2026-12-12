"""Deterministic local data for comparing the five command line tools.

All sizes refer to generated data. No external source tree or user data
is scanned. Each generator can be rerun independently.
"""
import argparse
import json
import time
from pathlib import Path

import trees
import awkdata
import grepdata


# https://blood-lang.org/bjq publishes these counts and the field names.
# The timestamps, values, tag mix and key ordering are generated locally.
ACCESS_ROWS = 150_000
ACCESS_BYTES = 22_705_322
ENTRIES_BYTES = 142_781


def compact(item):
    return json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode()


def access(out, rows=ACCESS_ROWS):
    users = ["sam", "avani", "dan", "mari", "noé", "丽", "ravi", "jan", "bo", 'ma"ya']
    paths = ["jobs", "item", "orders", "search", "users", "books", "reports", "stats"]
    statuses = [200] * 10 + [201, 204, 304, 400, 404, 503]
    methods = ["GET", "GET", "GET", "POST", "PUT", "PATCH"]
    regions = ["us-east", "us-west", "eu-north", "ap-se"]
    with (out / "access.ndjson").open("wb") as stream:
        for i in range(rows):
            bits = (i * 2654435761) & 0xFFFFFFFF
            user = bits % 8191
            tags = [methods[(bits >> 18) % len(methods)], regions[bits % 4]]
            # One quarter of requests report a client. The mix of 27,032 web
            # clients and 10,468 cron jobs gives the published UTF-8 byte count.
            # Multiplication by a coprime permutes the request numbers.
            client = (i * 65537) % ACCESS_ROWS
            if client < ACCESS_ROWS // 4:
                tags.append("web" if client < 27_032 else "cron")
            record = {
                "id": i + 1,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1713899215 + i)),
                "user": {"id": user, "name": f"{users[user % len(users)]}{user}"},
                "status": statuses[(bits >> 20) % 16],
                "path": f"/api/{paths[(bits >> 8) % 8]}/{bits % 4096}",
                "ms": (bits >> 13) % 932,
                "tags": tags,
            }
            if i % 5 == 2:
                record = dict(reversed(list(record.items())))
            stream.write(compact(record) + b"\n")
        if rows == ACCESS_ROWS and stream.tell() != ACCESS_BYTES:
            raise ValueError(f"expected {ACCESS_BYTES} NDJSON bytes, got {stream.tell()}")
    entries = [{"key": f"k{i}", "value": i} for i in range(5_000)]
    size = (out / "entries.json").write_bytes(compact(entries))
    if size != ENTRIES_BYTES:
        raise ValueError(f"expected {ENTRIES_BYTES} array bytes, got {size}")


GENERATORS = {"jq": access, "grep": grepdata.generate, "awk": awkdata.generate,
              "fd": trees.find, "du": trees.usage, "large": awkdata.generate_large}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("tools", nargs="*")
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    for name in args.tools or GENERATORS:
        if name not in GENERATORS:
            parser.error(f"unknown generator {name!r}")
        GENERATORS[name](args.root)
        print(f"generated {name} data in {args.root}", flush=True)


if __name__ == "__main__":
    main()
