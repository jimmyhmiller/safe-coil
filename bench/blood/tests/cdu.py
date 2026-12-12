#!/usr/bin/env python3
"""Check disk accounting independently and compare with the installed bdu."""
import argparse
from difflib import unified_diff
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile


def create(p):
    for d in ("left/sub", "right", "cache", "not-cache", ".hidden", "other/only/child"):
        (p / d).mkdir(parents=True)
    for name, content in {
        'sample"q.X': b'a' * 17, 'space here.txt': b'abcdef', "plain": b"",
        ".hidden/😀": b"secret", "right/nested.txt": b"123", "left/shared": b"shared contents",
        "left/sub/tiny.txt": b"t", "left/sub/file.gz": b'z' * 11000,
        "other/only/child/lemon": b"citrus", "not-cache/CACHEDIR.TAG": b"invalid",
        "cache/CACHEDIR.TAG": b"Signature: 8a477f597d28d172789f06886806bc55\n# custom\n",
        "cache/data": b"large" * 7400, "right/.secret.txt": b"dot", "final.": b"x",
    }.items():
        (p / name).write_bytes(content)
    with (p / "left/sparse").open("wb") as f:
        f.seek(2**24)
        f.write(b"Z")
    # Resource data consumes blocks but is not part of the main file.
    (p / "right/nested.txt/..namedfork/rsrc").write_bytes(b"r" * 17002)
    os.link(p / "left/shared", p / "right/alias")
    os.symlink("../plain", p / "right/empty-link")
    os.mkfifo(p / "named-pipe")


def count_tree(root, each=False):
    disk = apparent = files = dirs = links = 0
    seen = set()
    for p in [root, *root.rglob("*")]:
        s = p.lstat()
        link = p.is_symlink()
        folder = not link and p.is_dir()
        dirs += folder
        files += not link and p.is_file()
        links += link
        key = s.st_dev, s.st_ino
        if not each and key in seen:
            continue
        seen.add(key)
        disk += s.st_blocks * 512
        if not folder:
            apparent += s.st_size
    return dict(disk_bytes=disk, apparent_bytes=apparent, file_count=files,
                symlink_count=links, dir_count=dirs, error_count=0)


def call(tool, cwd, flags, data=b""):
    r = subprocess.run([tool, *shlex.split(flags)], cwd=cwd, capture_output=True,
                       input=data, timeout=45)
    if r.returncode not in (0, 1, 2):
        raise AssertionError((tool, flags, r.returncode, r.stderr[-700:]))
    return r


def normalize(r):
    out = r.stdout
    if out.startswith(b"{"):
        doc = json.loads(out)
        for root in doc.get("roots", [doc]):
            root.pop("scan_ms")
        return json.dumps(doc, sort_keys=True, ensure_ascii=False, indent=1)
    if out.startswith((b"cdu: ", b"bdu: ")):
        text = re.sub(rb'\b[cb]du: ', b'du: ', out)
        return re.sub(rb'scan=\d+ms', b'scan=0ms', text).decode()
    if b"\t" in out:
        return "\n".join(sorted(out.decode().splitlines()))
    return repr(out)


def cases():
    yield from ("", "-s", "-sh", "-sb", "-sc", "-sk", "-sm", "-sa", "-sbh", "-s --si",
                "-ksl", "-bscl", "-csh", "-k", "-m", "-b", "-bk", "-mk", "-mb",
                "-k -d1", "-c -d 0", "-ks -t 999999M", "-sbc --min-bytes 100G",
                "-k -t 4K", "-b -t 1.5KiB", "-b -l", "-b -x", "-b -L", "-sL",
                "-bs left right", "-bs left/shared right/alias", "-bs plain plain",
                "-bsc left right", "-sb left/sub/file.gz", "-sb left/sparse", "-s named-pipe",
                "-s right/empty-link", "-s absent", "-s -E plain plain", "-s -L right/empty-link",
                "-b left/", "-s --exclude-caches", "--json absent", "--json plain",
                "--json left/shared", "--json right/empty-link", "--json named-pipe",
                "--json -a left right", "--json -a left/shared right/alias",
                "--json -a left left", "--no-tui --top 1", "--top 0", "--flat", "-a --flat",
                "--flat --sort name", "--tree --top 9", "--tree -d1",
                "--paths-only", "-a -0", "-0 --top 3", "--paths-only --sort name",
                "--paths-only --sort count", "--json -j1", "--by-ext", "-a --by-ext",
                "--by-ext --top 3", "--json --by-ext", "--json --by-ext --min-bytes 4k",
                "--json --sort name", "--json --sort count", "--json -d0", "--json -d1",
                "--json --top 0", "--json --top 2", "--json -a --top 5", "--json -j 2",
                "--json -j 0", "--json -L", "--json -l", "--json -L -l", "--json --exclude-caches",
                "--json --exclude-kernfs", "--json -r", "--no-tui --si", "-a --top 2",
                "-j q", "--sort wrong", "--min-bytes 1zx", "-d -1", "--top -2", "--invalid",
                "--no-tui -d 0", "--json --flat", "--json --tree", "--json --paths-only")
    for pattern in ("*.txt", "left", "sub", "cache/", "left/*", "left/**", "./left/sub/*",
                    "right/alias", "*/nested.txt", ".hidden", "*here*", "left/sub", "sparse", "plain"):
        yield f"--json -a -E {shlex.quote(pattern)}"
    for size in ("0", "1", "1b", "4k", "4K", "4kb", "4ki", "4KiB", "0.5M", "1.5m", "1G", "3.14"):
        yield f"--json --min-bytes {size}"


def compare(cwd, tool, ref, flags):
    b, c = [call(p, cwd, flags) for p in (ref, tool)]
    want, got = normalize(b), normalize(c)
    if c.returncode == b.returncode and want == got and not (b.returncode == 2 and b.stderr and not c.stderr):
        return True
    delta = [s for s in unified_diff(want.splitlines(), got.splitlines(), n=0) if s[:1] in "+-"][2:]
    print(flags, b.returncode, c.returncode, repr([x[:86] for x in delta[:4]]),
          (b.stderr[:48], c.stderr[:48]) if c.returncode != b.returncode else "")
    return False



def verify(tool, ref, root):
    for many in (False, True):
        body = count_tree(root, many)
        for jobs in (1, 2, 4):
            result = call(tool, root, f"--json -j{jobs} " + ("-l" if many else ""))
            actual = json.loads(result.stdout)
            assert result.returncode == 0 and all(actual[k] == v for k, v in body.items()), (actual, body)
    total = int(subprocess.check_output(["/usr/bin/du", "-sk", "."], cwd=root).split()[0])
    assert total == int(call(tool, root, "-sk").stdout.split()[0])
    for exp, imp in [(tool, ref), (ref, tool), (tool, tool)]:
        exported = call(exp, root, "-o -")
        assert exported.returncode == 0 and json.loads(exported.stdout)[0] == 1
        loaded = call(imp, root, "-f - --json", exported.stdout)
        actual, expected = json.loads(loaded.stdout), count_tree(root)
        assert loaded.returncode == 0 and all(actual[k] == v for k, v in expected.items()), (exp, imp, actual, expected)
    for data in ("", "null", "[]", "[2,0,{},[]]", '[1,0,{},[{"name":"ok","asize":-1}]]',
                 '[1,0,{},[{"name":"x"},{"name":"../bad"}]]',
                 '[1,0,{},[{"name":"x","asize":9223372036854775807},{"name":"y","asize":3}]]'):
        result = call(tool, root, "-f - --json", data.encode())
        assert result.returncode == 2 and result.stderr and not result.stdout, (data, result)
    a = call(tool, root, "-b --hardlink-charge lca")
    b = call(tool, root, "-b")
    def rows(result):
        return {name: int(size) for size, name in (r.split(b"\t") for r in result.stdout.splitlines())}
    assert rows(a)[b"."] == rows(b)[b"."]
    assert rows(a)[b"./left"] + len(b"shared contents") == rows(b)[b"./left"]


def ranks(tool, root):
    # Compare bounded per-worker heaps to the complete, unpruned ranking.
    # Duplicate basenames and equal block counts exercise the tie breaks.
    root.mkdir()
    for i in range(60):
        parent = root / f"d{i}" / ("nested" if i % 2 == 0 else "a")
        parent.mkdir(parents=True)
        for j in range(38):
            path = parent / f"v{j:02}.txt"
            path.write_bytes(b"z" * ((19 * i + 137 * j) % 8171))
        os.symlink("v01.txt", parent / "link")
        os.link(parent / "v33.txt", root / f"alias-{i}")
    for flags in ("", "-a", "-d 2", "-a -t 3200", "-l", "--hardlink-charge lca"):
        def get(j, n):
            result = call(tool, root, f"--json {flags} -j{j} --top {n}")
            assert result.returncode == 0 and not result.stderr, result
            doc = json.loads(result.stdout)
            doc.pop("scan_ms")
            return doc
        unbounded = get(1, 2**63 - 1)
        for jobs, k in [(1, 1), (2, 7), (4, 20), (12, 137)]:
            want = dict(unbounded)
            for key in ("entries", "top_dirs", "top_files"):
                want[key] = want[key][:k]
            if k < want["total_entries"]:
                want["truncated"] = True
            actual = get(jobs, k)
            assert actual == want, (flags, jobs, k, [key for key in want if actual.get(key) != want[key]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", required=True, type=Path)
    ap.add_argument("--reference", required=True, type=Path)
    args = ap.parse_args()
    tool, ref = args.bin.resolve(), args.reference.resolve()
    with tempfile.TemporaryDirectory(prefix="cdu-") as d:
        root = Path(d)
        create(root)
        results = [compare(root, tool, ref, flags) for flags in cases()]
        os.symlink(".", root / "cycle")
        os.symlink("left", root / "directory-link")
        os.symlink("absent", root / "broken")
        results += [compare(root, tool, ref, flag) for flag in
                    ("-sL", "-sbL", "-sblL", "-s", "--json -L", "--json -L -l", "--json -a")]
        for entry in ("cycle", "directory-link", "broken"):
            (root / entry).unlink()
        print(f"{sum(results)}/{len(results)} disk usage comparisons matched")
        verify(tool, ref, root)
        print("Independent accounting, hard links, ncdu exchange and invalid input passed")
        ranks(tool, root / "ranks")
        print("Bounded and exhaustive rankings agreed across worker counts")
        return int(not all(results))


if __name__ == "__main__":
    raise SystemExit(main())
