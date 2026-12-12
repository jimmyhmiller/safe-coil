#!/usr/bin/env python3
"""Compare cfd to bfd on temporary files and real Git indexes."""
import argparse
from collections import Counter
import os
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile


def fixture(base):
    for name in ("src/empty", "src/deep/end", "src/hide", "sub", ".hidden", "out", ".git/info",
                 "ignore/inner", "unread", "jpg.dir/next.jpg", "unicode/🪶"):
        (base / name).mkdir(parents=True, exist_ok=True)
    for name, data in {
        ".gitignore": "*.skip\n*.cache\n!ok.cache\nout/\n",
        ".git/info/exclude": "private\n",
        ".ignore": "*.tmp\n!yes.skip\nignore/*\n!ignore/inner\n",
        ".fdignore": "yes.skip\n!show.tmp\nsrc/hide/\n**/*.bak\n!**/kept.bak\n",
        "src/deep/kept.bak": "restore", "not.bak": "", "sub/temp.bak": "",
        "a.txt": "1234", "a1.rs": "", "ẞ": "©", "Zed.JPG": "picture", "AB.js": "1234567",
        "two words.jpeg": "", "abc[0].txt": "hello", "a.tar.gz": "X", "book.tmp": "",
        "src/.ignore": "!show.skip\n", "src/show.skip": "", "src/denied.skip": "",
        "src/hide/file": "", "out/f": "data", "private": "", "ignore/i": "", "ignore/inner/x": "",
        "sub/many.dots.jpg": "x", ".jpg": "J", "show.tmp": "", "yes.skip": "", "ok.cache": "OK",
        "src/deep/A9.RS": "abc", "src/deep/1.rs": "xyz", ".hidden/file.rs": "1",
        "src/deep/old.txt": "z" * 2048, "a-b.rs": "X", "sub/test": "x", "sub/.private": "",
        "src/run": "#!/bin/true\n", "src/empty.sh": "", "unicode/café": "", "sub/old": "a",
        "--file": "", "literal$().txt": "", "name;with quotes'.txt": "", ".hidden/.secret": "",
    }.items():
        (base / name).write_text(data)
    for name in ("src/run", "src/empty.sh"):
        (base / name).chmod(0o755)
    for name in ("src/deep/old.txt", "sub/old"):
        os.utime(base / name, (981072000, 981072000))
    for name, target in (("folder", "src"), ("cycle", "."), ("missing", "nowhere"),
                         ("link.txt", "a.txt"), ("src/deep/up", "..")):
        (base / name).symlink_to(target)
    os.mkfifo(base / "pipe")
    with socket.socket(socket.AF_UNIX) as endpoint:
        endpoint.bind(str(base / "sock"))


def cases():
    yield from ("", "'' .", "'' ./", "'' src", "'' src/ sub", "'' ./src", "'' a.txt",
                "'' missing-path", "'' missing-path src", "-C src", "-C .. '' work/src", "-C absent",
                "-H", "-I", "-u", "--no-ignore-vcs", "-L", "-uL", "-L --no-follow", "--one-file-system",
                "--prune", "--prune src", "--prune -t d", "-0", "-a", "-0a", "--strip-cwd-prefix=never",
                "-0 --strip-cwd-prefix=always", "--strip-cwd-prefix", "--strip-cwd-prefix=auto",
                "-H --strip-cwd-prefix=always '' .", "'' . -j 1", "-q", "-q no_mAtCH", "--has-results a",
                "-j 2 -H", "-j 0", "-j 1 --hidden", "-d 0", "--min-depth 0", "--max-depth=1",
                "--exact-depth 0", "-d 2 --min-depth 2", "--min-depth 4", "--exact-depth=3",
                "-d 2 --exact-depth 1", "-e .jpg", "-e jpg", "-u -e jpg", "-e jpg -e rs", "-e tar.gz",
                "--extension TXT", "-e rs 1", "-e jpg -t d", "-e jpg -t f", "--type file -e .TXT",
                "-g '*.jpg'", "-u -g '*.*'", "-g 'A?.*'", "-p -g '*/deep/*.rs'", "-g -F a",
                "-g '*[0-9].rs'", "-s -F A", "-F 'abc[0]'", "-p 'src/deep'", "-p '/deep/'",
                "'src/deep'", "-pi 'DEEP|WORD'", "-sa 'A|B'", "-i 'A|B'", "-g '*rs' --and '*1*'",
                "'[0-9]\\.rs$'", "'^a'", "'(txt|jpg)$'", "'^a' --and 'rs$'", "-F -i A --and .rs",
                "-c always 'txt|rs'", "-c always -p '/src/'", "-c always -ap '/src/'", "-c never .",
                "-c always -g '*.txt'", "-c always -i -F 'a'", "-c always --and 'rs$' 1",
                "--color auto", "--color must", "-E src", "-E 'src/*'", "-E '*/deep'",
                "-E 'src/'", "-E '/src'", "-E 'src/**/1.rs'", "-E '*.txt' -E '*.jpg'",
                "-E 'src/deep'", "-E 'deep/'", "-E '/sub/*'", "-E '*old*'", "-H -E '.*'",
                "-t e -t f", "-t d -t e", "-t d -t f", "-t x -t f", "-t d -t x", "-t l -t f",
                "-t x -t e", "-t x -t l", "-t s -t p", "-t l -L", "-t e -t l", "-S +1b -S -4b", "-S +0b", "-S +1 -S -4",
                "-S +1 -S 2", "-L -S +2b", "-t l -S -10b", "-t p -t x", "-L -t e", "--changed-before 2010-01-01", "--changed-within 2020-02-01",
                "--changed-within '2 hours'", "--changed-before 2h",
                "--changed-before 2002-01-01T23:00:00Z", "--changed-within tomorrow",
                "-1 '^Zed'", "--max-results 1 Zed", "-1 -x /bin/echo", "'['", "--bad", "-t", "-j -2",
                "--type nonsense", "-d none", "--min-depth bad", "--max-results -1", "-- -",
                "-x /bin/echo ';' '^Zed'", "'^Zed' -x /bin/echo", "-e txt -x /bin/echo '{/}' '{.}' '{//}' '{/.}' 'A{}B'",
                "-e txt -X /usr/bin/printf '%s\\n' '{}'", "-e txt -X /usr/bin/printf '%s\\n' 'a{/}b'",
                "-e txt -X /bin/echo '{}' '{/}'", "'^Zed' -x /usr/bin/false")
    # Each of the two roots supplies a single hit. Echo prints one record
    # per child, so separate invocations cannot pass by producing the same
    # paths in a different order. Repeated roots must preserve duplicates.
    yield from (
        r"-j 1 '^old(\.txt)?$' src sub -X /bin/echo batch '{}'",
        r"-j 1 '^old(\.txt)?$' src sub -X /bin/echo batch",
        r"-j 1 '^old(\.txt)?$' src sub -X /bin/echo 'name={/}'",
        r"-j 1 '^a1\.rs$' . . -X /bin/echo batch '{}'",
        r"-j 1 '^old(\.txt)?$' src sub -X /usr/bin/false",
        r"-j 1 '^old(\.txt)?$' src sub -x /bin/test '{/}' = old",
    )
    for kind in "f d l x e s p b c file directory dir symlink executable empty socket pipe block-device char-device".split():
        yield "-u -t " + kind
    for size in ("+2", "-2", "0", "+0", "-0", "1b", "2", "2ki", "2KiB", "-1K", "+1.5k",
                 "+1kb", "1G", "1GB", "2t", "1mi", "3z", "-x", "+", "3.14"):
        yield "-u -S " + size


def index_cases(base, env):
    def git(*args):
        subprocess.run(["git", *args], cwd=base, env=env, check=True, capture_output=True)
    git("init", "-q")
    (base / "project/.hidden").mkdir(parents=True)
    for name in ("project/.hidden/item", "a", "project/longsimilar1.rs", "project/longsimilar2.rs",
                 "project/empty", "missing", "script", "with space"):
        (base / name).write_text("" if name == "project/empty" else name)
    (base / "sym").symlink_to("a")
    (base / "script").chmod(0o755)
    git("add", "--all")
    (base / "missing").unlink()
    (base / "new").write_text("untracked")
    for version in ("2", "4"):
        git("update-index", "--index-version=" + version)
        assert int.from_bytes((base / ".git/index").read_bytes()[4:8], "big") == int(version)
        # Traversal flags alone preserve the deleted entry named missing.
        # Filters requiring live file metadata should still omit it.
        for options in ("", "-H", "-I", "-u", "-a", "-0", "-t x", "-t e", "-t l", "-t d",
                        "-L", "--one-file-system", "-L --one-file-system", "-L -t f", "-L -t x",
                        "--one-file-system -S +1b",
                        "-t f", "-e rs", "-S +1", "'' project", "-d 1", "--min-depth 2",
                        "-E project", "-E '*.rs'", "-C project", "--prune", "-p project", "-H -C project"):
            yield "--tracked " + options
        yield r"--tracked -j 1 '^longsimilar1\.rs$' project . -X /bin/echo batch '{}'"


def compare(root, env, case, reference, binary):
    args = shlex.split(case)
    delimiter = b"\0" if any(a in ("-0", "--print0", "-0a") for a in args) else b"\n"
    def run(tool):
        r = subprocess.run([tool, *args], cwd=root, env=env, capture_output=True, timeout=20)
        if r.returncode not in (0, 1, 2):
            raise AssertionError((tool, args, r.returncode, r.stderr[:400]))
        records = r.stdout.split(delimiter)
        return r.returncode, Counter(records), r.stderr, r.stdout
    want, saw = run(reference), run(binary)
    if "-j" in args and args[args.index("-j") + 1] == "1" and want[3] != saw[3]:
        print(f"{case!r} serial output differs")
        return False
    if want[:2] != saw[:2] or (want[0] == 2 and not saw[2]):
        print(f"{case!r}  status {want[0]}/{saw[0]}  missing {list((want[1]-saw[1]).items())[:3]}  "
              f"extra {list((saw[1]-want[1]).items())[:3]}  {want[2][:82]!r} / {saw[2][:82]!r}")
        return False
    return True


def stress(tool, root, env):
    # Multiple kernel buffers, late local rules, a wide frontier, a deep
    # branch and names whose newlines must survive a NUL-delimited walk.
    expected = []
    def add(p):
        p.touch()
        expected.append(b"./" + os.fsencode(p.relative_to(root)))
    for i in range(1800):
        add(root / f"filename for a large directory {i:05d}.rs")
    for i in range(120):
        d = root / f"dir-{i}"
        for j in range(3):
            child = d / f"child-{j}"
            child.mkdir(parents=True)
            add(child / "new\nline")
            (child / "skip.tmp").touch()
    deep = root.joinpath(*(["x"] * 270))
    deep.mkdir(parents=True)
    add(deep / "found")
    (root / ".ignore").write_text("**/*.tmp\n")
    for jobs in [1, 2, 4, 12]:
        r = subprocess.run([tool, "-t", "f", "-0", "-j", str(jobs)], env=env,
                           cwd=root, capture_output=True, check=True, timeout=30)
        assert not r.stderr and r.stdout.endswith(b"\0")
        records = r.stdout[:-1].split(b"\0")
        assert sorted(records) == sorted(expected), (jobs, len(records), len(expected),
                                                     (Counter(expected) - Counter(records)).most_common(3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", type=Path, required=True)
    ap.add_argument("--reference", type=Path, required=True)
    opts = ap.parse_args()
    binary, ref = opts.bin.resolve(), opts.reference.resolve()
    with tempfile.TemporaryDirectory(prefix="cfd-", dir="/tmp") as where:
        base = Path(where).resolve()
        work, repo = base / "work", base / "repo"
        work.mkdir()
        repo.mkdir()
        env = dict(os.environ, HOME=str(base), XDG_CONFIG_HOME=str(base), GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_INDEX_VERSION="2", LC_ALL="C")
        fixture(work)
        results = [compare(work, env, case, ref, binary) for case in cases()]
        results += [compare(repo, env, case, ref, binary) for case in index_cases(repo, env)]
        results.append(compare(base, env, "--tracked", ref, binary))
        (base / "stress").mkdir()
        stress(binary, base / "stress", env)
        print("Serial and parallel multibuffer, deep and wide tree checks passed")
        print(f"{sum(results)}/{len(results)} file-finder comparisons matched")
        return int(not all(results))


if __name__ == "__main__":
    raise SystemExit(main())
