#!/usr/bin/env python3
"""Check cgrep against bgrep with a fresh synthetic directory and piped stdin."""

import argparse
import bz2
from compression import zstd
import gzip
import hashlib
import json
import lzma
import os
from pathlib import Path
import random
import re
import shlex
import subprocess
import tempfile


def json_records(data):
    """Keep all JSON fields except measured wall-clock durations."""
    def stable(v):
        return {k: x for k, x in v.items() if k not in {"elapsed", "elapsed_total"}}

    return [json.loads(line, object_hook=stable) for line in data.splitlines()]


def normalized(argv, output, sep):
    if "--json" in argv:
        return json_records(output)
    if "--stats" in argv:
        return re.sub(rb"(?m)^[0-9.]+ seconds ", b"<duration> seconds ", output)
    if sep is None:
        return output
    # Only the order of entire records is unspecified in parallel tree scans.
    # Preserve duplicates and check the trailing delimiter as well.
    return output.endswith(sep), sorted(output.split(sep))


class Suite:
    def __init__(self, tool, reference, root):
        self.tool = tool
        self.reference = reference
        self.root = root
        self.count = 0
        self.bad = 0
        self.env = {
            "HOME": str(root),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "LC_ALL": "C.UTF-8",
        }
        for key in ("ASAN_OPTIONS", "TSAN_OPTIONS", "UBSAN_OPTIONS"):
            if key in os.environ:
                self.env[key] = os.environ[key]

    def put(self, name, contents):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(contents.encode() if isinstance(contents, str) else contents)

    def run(self, binary, argv, data, env, tty=False):
        kwargs = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
        kwargs.update(timeout=20, cwd=self.root, env=self.env | env)
        if not tty:
            return subprocess.run([binary, *argv], capture_output=True, **kwargs)

        # Keep the slave open while reading the terminal's output. These
        # cases are a handful of short lines, well below a terminal buffer.
        master, slave = os.openpty()
        try:
            result = subprocess.run([binary, *argv], stdout=slave, stderr=subprocess.PIPE, **kwargs)
            os.set_blocking(master, False)
            output = bytearray()
            while True:
                try:
                    chunk = os.read(master, 4096)
                except BlockingIOError:
                    break
                if not chunk:
                    break
                output.extend(chunk)
            result.stdout = bytes(output)
            return result
        finally:
            os.close(slave)
            os.close(master)

    def check(self, argv, data=None, *, status=None, output=None, sep=None, env=None, tty=False):
        """Compare stdout, exit code and presence of diagnostics independently."""
        self.count += 1
        if isinstance(argv, str):
            argv = shlex.split(argv)
        if isinstance(data, str):
            data = data.encode()
        try:
            expected, actual = (self.run(exe, argv, data, env or {}, tty)
                                for exe in (self.reference, self.tool))
            ok = (
                expected.returncode in ({0, 1} if status is None else {status})
                and actual.returncode == expected.returncode
                and bool(actual.stderr) == bool(expected.stderr)
                and not any(text in actual.stderr for text in
                            [b"runtime error:", b"AddressSanitizer", b"ThreadSanitizer"])
                and (output is None or actual.stdout == output)
                and normalized(argv, actual.stdout, sep) == normalized(argv, expected.stdout, sep)
            )
        except (subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            print(f"FAIL {argv!r} {error}")
            self.bad += 1
            return
        if not ok:
            self.bad += 1
            print(f"FAIL {argv!r} data {repr(data[:72]) if data else None}")
            for label, result in (("bgrep", expected), ("cgrep", actual)):
                digest = hashlib.sha256(result.stdout).hexdigest()[:12]
                print(f"  {label} exit {result.returncode}, sha {digest}, "
                      f"{result.stdout[:170]!r}, {result.stderr[:120]!r}")


def lines(t):
    sample = b"  one\nfoo foo!\nbar\n\nFoo\nfoobar\nmiddle\nlast\nfoo"
    t.put("one.txt", sample)
    t.put("two.txt", "FOO\nfoo\nbar foo\nbar\n")
    t.put("none.txt", "not here\n")
    t.put("patterns", b"^bar\r\nlast")
    t.put("zero", "")
    t.put("config", "# one argument per line\n--line-number\n--ignore-case\n")

    t.check("foo", sample, output=b"foo foo!\nfoobar\nfoo\n", status=0)
    t.check("-nbo foo", sample, output=b"2:6:foo\n2:10:foo\n6:24:foo\n9:43:foo\n", status=0)
    t.check("-c foo", sample, status=0, output=b"3\n")
    t.check("--count-matches foo", sample, status=0, output=b"4\n")
    t.check("absent", sample, status=1, output=b"")
    t.check("-q foo", sample, status=0, output=b"")
    t.check("-m0 foo missing", status=1, output=b"")
    for args in [
        "foo -", "foo one.txt", "foo - two.txt", "-F 'foo!' one.txt", "-sS foo one.txt",
        "-S Foo one.txt", "-wi foo one.txt", "-xi foo one.txt", "-v foo one.txt",
        "--column fo one.txt", "-bno fo one.txt", "--vimgrep fo one.txt",
        "-C1 -n foo one.txt", "-A1 -B2 -n foo one.txt", "--heading -n foo one.txt two.txt",
        "--heading -H -p foo one.txt two.txt", "--no-filename -n foo one.txt two.txt",
        "--passthru -n foo one.txt", "--trim -n one one.txt",
        "--field-match-separator=' | ' --field-context-separator=' > ' -C1 -n foo one.txt",
        "--context-separator=next -C1 foo one.txt", "--no-context-separator -C1 foo one.txt",
        "-m1 -A1 -n foo one.txt", "-m2 -c foo one.txt", "-M4 foo one.txt",
        "-M4 --max-columns-preview foo one.txt", "-0 -H -n foo one.txt", "-co fo one.txt",
        "-l foo one.txt two.txt none.txt", "--files-without-match foo one.txt none.txt",
        "-c --include-zero foo one.txt none.txt", "--count-matches --include-zero foo none.txt",
        "-e foo -e bar one.txt", "-f patterns one.txt", "-f zero one.txt", "-F -e '!' -e bar one.txt",
        "-f - one.txt", "-r '[$0]' foo one.txt", "--line-buffered -n foo one.txt",
        "--block-buffered -n foo one.txt", "--color always -n foo one.txt",
        "--color never --heading -H foo one.txt", "--json foo one.txt", "--json absent one.txt",
        "--json -n -C1 foo one.txt", "--json -v foo one.txt", "--stats foo one.txt",
        "-j1 --sort path foo two.txt one.txt", "--mmap --no-mmap foo one.txt",
    ]:
        t.check(args, b"foo\nbar\n" if "-f -" in args else b"plus foo\n")
    smart = "fooA\nFooA\nFOOA\nfooa\nFOOa\nfoo0\nFOO0\nᾈ\nᾀ\nǅ\nǆ\n"
    for pattern in [r"\x46oo", r"\x{0046}oo", r"f\pL\pL", r"foo\p{Lu}", r"foo[[:upper:]]",
                    r"(?<NAME>foo)", r"(?x)foo # UPPER", r"foo[0-z]", r"foo[^A]", "ᾈ", "ǅ"]:
        for engine in ["default", "pcre2", "auto"]:
            t.check(["-S", "--engine", engine, pattern, "-"], smart)
    for name in ["L", "L&", "LC", "Lu", "Ll", "Lt", "Latin", "latin"]:
        t.check(["-P", rf"\p{{{name}}}", "-"], smart)
    for name in ["l", "Lc", "lu", "LU", "Letter"]:
        t.check(["-P", rf"\p{{{name}}}", "-"], smart, status=2)
    long_lines = "foo foo!\nfoo\nfoob\nbar lines\nλfooβ\nfoo foo foo\nlast foo"
    for args in [
        "-n -M4 foo", "-n -M8 --max-columns-preview foo", "-M4 -r XX foo",
        "-M4 --max-columns-preview --column foo", "-M4 --max-columns-preview -r XX foo",
        "-M4 --max-columns-preview --color always foo", "-M2 --max-columns-preview -o foo",
        "-M4 --stats foo", "-C1 -M4 --column foo", "-nbo -r XX foo",
        "--vimgrep -r XY foo", "--vimgrep --color always foo", "-I --vimgrep foo",
        "--vimgrep --heading foo", "-N --column foo", "--stats --color=always foo",
        "-m1 --json foo", "-m2 --stats foo", "--json -q foo", "--stats -m1 -A1 foo",
        "-c -m1 -A1 foo", "-m1 --passthru -n foo", "-m2 --passthru -r XX foo",
    ]:
        t.check(args, long_lines)
    for args in [
        "--stats -m2 -nbo -C2 foo one.txt two.txt", "--stats --heading foo one.txt two.txt",
        "--passthru -A1 -n foo", "-A1 --passthru -n foo", "-B1 -C2 -n foo",
        "-v -C1 --column foo", "-v -C1 -nbo foo", "-v -C1 --vimgrep foo",
        "-v -C1 -r XX foo", "-v -C1 --color always foo", "-v -C1 --json foo",
        "--json --passthru none", "--stats -v -o -C1 foo",
    ]:
        t.check(args, b"a\nb\nc\nfoo foo!\nx\ny\nz\n")
    link = "docs/notes ✨.txt"
    t.put(link, "foo\n")
    for target in ["default", "file", "file://{path}:{line}", "vscode", "vscode-insiders",
                   "kitty", "none"]:
        t.check(["-Hn", "--color=always", "--hyperlink-format", target, "foo", link])
    for options in [["--files"], ["-l", "foo"], ["-Hc", "foo"], ["-H", "--heading", "foo"],
                    ["-H", "--path-separator", "~", "foo"]]:
        t.check(["--color=always", "--hyperlink-format=default", *options, link])
    t.check(["--color=never", "--hyperlink-format=default", "-H", "foo", link])
    t.check(["--hyperlink-format=invalid", "foo", link], status=2)
    for sep in ["", "\\", r"\\", r"\t", r"\n", r"\0", r"\x00", r"\x3A", r"\x7f"]:
        t.check(["-H", "--path-separator", sep, "foo", link])
    for sep in ["é", "xx", r"\x", r"\x80", r"\Z"]:
        t.check(["-H", "--path-separator", sep, "foo", link], status=2)
    for sep in ["", r"\t", r"\x09", "λ", "\r"]:
        t.check(["-C1", "-n", "--context-separator", sep, "--field-match-separator", sep,
                 "--field-context-separator", sep, "foo", "-"], sample)
    for key in ["max-count", "max-columns", "max-depth", "max-filesize"]:
        t.check([f"--{key}=18446744073709551615", "foo", link])
        t.check([f"--{key}=18446744073709551616", "foo", link], status=2)
        t.check([f"--{key}=-0", "foo", link], status=2)
    t.check(["--max-filesize=18014398509481983K", "foo", link])
    t.check(["--max-filesize=18014398509481984k", "foo", link], status=2)
    for settings in [{}, {"TERM": "dumb"}, {"TERM": "xterm"}, {"TERM": "xterm", "NO_COLOR": ""},
                     {"TERM": "xterm", "CLICOLOR": "0"}]:
        t.check("foo one.txt two.txt", env=settings, tty=True)
        t.check("--color auto foo -", sample, env=settings, tty=True)
        t.check("--pretty foo -", sample, env=settings, tty=True)
    t.check("foo -", b"foo\n", env={"TERM": "dumb"}, tty=True, output=b"foo\r\n")
    t.check("-n foo -", b"foo\n", env={"TERM": "dumb"}, tty=True, output=b"1:foo\r\n")
    for key in ["BGREP_CONFIG_PATH", "RIPGREP_CONFIG_PATH"]:
        t.check("foo one.txt", env={key: "config"})
        t.check("--no-config foo one.txt", env={key: "config"})
    for args in [
        "missing-pattern missing", "--no-messages foo missing", "--unknown-option foo",
        "--max-count=-1 foo one.txt", "-f missing one.txt", "--encoding unsupported foo",
        "'[abc' one.txt", "'(?=a)' one.txt", "'(a)\\1' one.txt", "-tgarbage foo one.txt",
    ]:
        t.check(args, status=2)


def regex(t):
    data = ("λ foo λ foo\nid=7 token=abc_2\nid=898 token=foo\n"
            "Föö Γειά École café\nfoo == foo\nno == yes\nnaïve naïve\n"
            "ababba\nabc abc!\nλ42\n0123456\nempty field=\n")
    expressions = [
        r"^id=[0-9]+", r"(?i)foo", r"(?i:föö)", r"(?i)ÉCOLE", r"\bfoo\b", r"\Boo",
        r"foo|id|token", r"fo{1,2}", r"[a-z]{2,5}?", r"[^ =]+", r"\w+", r"[\d_]+",
        r"\p{L}+", r"\p{N}+", r"[[:alpha:]]+", r"\x66oo", r"\Afoo", r"foo\z",
        r"^$", r"$", r"^", r".?", r"", r"a*", r"(foo|bar)(?: == )?", r"[a-f0-9]{2,4}",
        r"λ(?:42| foo)", r"(?m)^foo", r"^\s*id=(\d+)", r"(?i)(foo|café)",
    ]
    for pattern in expressions:
        for flag in ("-n", "-bo", "-c"):
            t.check([flag, pattern, "-"], data)
    for pattern in [
        r"(?<=id=)[0-9]+", r"(?<!no )==", r"[A-Za-z]+(?= == )", r"foo(?!\s*==)",
        r"(\w+) == \1", r"(\w+)\s+\1\b", r"(?<lhs>\w+) == \k<lhs>",
        r"(?<=λ )foo", r"(?>a|ab)b", r"a++b", r"foo\K == ", r"(?i)(\w+) == \1",
    ]:
        for flags in (["-P"], ["-Pbo"], ["--engine=auto", "-c"]):
            t.check([*flags, pattern, "-"], data)
    for pattern in [
        r"(\w+) == \g{1}", r"(?<left>\w+) == \k{left}", r"(?<left>\w+) == \k'left'",
        r"\h+", r"\V+", r"\R", r"\G.", r"\Q==\E", r"\Qx.a+\E", r"[\Q.^[]\E]",
    ]:
        t.check(["-Pbo", pattern, "-"], data + "x.a+ x.a\\nfoo\vtab\tz\n")
    for pattern in [
        r"foo(?!\w)", r"(?![a-z])\w+", r"foo(?!(?:!))", r"\b{start}", r"\b{end}",
        r"\b{start-half}", r"\b{end-half}", r"(?-u:\w+)", r"(?-u:.)", r"(?-u:\d+)\w+",
        r"a++", r"a**", r"a+{2}", r"a?{2}", r"a{2}{2}", r"a*+b",
    ]:
        t.check(["-bo", pattern, "-"], data)
    for pattern in [r"foo(?!z+)", r"\Z", r"(?<1>a)", r"(?#comment)", r"a{,2}", r"[a\n]"]:
        t.check([pattern, "-"], data, status=2)
    t.check(["-r", "$2 = $1 ($$)", r"id=(\d+) token=(\w+)", "-"], data)
    t.check(["-or", "${name}:$1", r"id=(\d+) token=(?P<name>\w+)", "-"], data)
    t.check(["--no-unicode", "-o", r"\w+", "-"], data)
    t.check(["--auto-hybrid-regex", "-o", r"(?<=token=)\w+", "-"], data)
    t.check(["-P", "--no-pcre2-unicode", "-o", r"\w+", "-"], data)

    # Fixed suffix probes must retain the VM's offsets and capture order.
    names = "src7.rs\nΔ2.RS\nfoo3.rs\nbar4.rs\nfile.rs.bak\nfile99.rs\n.rs\n\n"
    for pattern in [
        r"[0-9]\.rs$", r"(?:foo|bar)?[0-9]\.rs$", r"(?:x?|bar)[0-9]\.rs$",
        r"([0-9])\.(rs)$", r"(\w){2}\.rs$", r"([0-9])\.(rs)\z", r"(foo|)[0-9].rs$",
        r"(?m)([0-9])\.rs$", r"^(\w){4}\.[a-z]{2}$", r"(?P<ext>\.[a-z]{2})$",
    ]:
        t.check(["-ibo", pattern, "-"], names)
        t.check(["-ir", "<$0/$1/$2>", pattern, "-"], names)
    t.check(["-Uibo", r"(?m)([0-9])\.rs$", "-"], names)
    # Every new prefix overlaps the previous bounded class run. A suffix
    # near the end leaves only the latest starts eligible.
    repeated = ("a" * 8000 + "b\n" + "a" * 8000 + "c\n" +
                "α" * 3000 + "b\n" + "aα" * 3000 + "b\n")
    for pattern in [r"aa[a]{3,9}b", r"aa[a]+b", r"[aα]{4,9}b", r"a[aα]{6,7}b"]:
        t.check(["-c", pattern, "-"], repeated)


def extended_regex(t):
    data = "aaab aab a bb aba b\nbbba ccc abcc 123\n"
    for pattern in [
        r"(?|(a)|(b))\1", r"(?|(?<x>a)|(?<x>b))", r"(?|(a)(b)|(a))\1\2",
        r"(?|(a)|(b))+", r"(?|a|b)(a)", r"(?|(a)|(b)(a))(b)?",
        r"(?|(?<x>a)|(?<y>b))", r"(?|(a)|(?<x>b))", r"(?<x>a)\g{x}",
        r"(a)\g1", r"(b)\g-1", r"(b)\g{-1}", r"(?<=a{1,3})b", r"(?<=(a|aaa))b",
        r"(?<=(a)\1)b", r"(a{1,3})(?<=\1)b", r"(?<=(a{1,2}|a{2,3}))b",
        r"(?<!a{2})b", r"(?>aa|a)ab", r"(?=a)\Ka", r"a\K", r"a{,2}", r"a{2",
        r"a++a", r"a**a", r"a?*", r"a+*", r"a???", r"[ab&&a]+", r"[a-z&&[^a]]+",
    ]:
        t.check(["-Por", "<$0,$1,$2,$x,$y>", pattern, "-"], data)
        t.check(["--engine=auto", "-bo", pattern, "-"], data)
    for pattern in [
        r"(?<=a*)b", r"(?<!.*)b", r"(?<=a{257})b", r"(?<=\R{129})b", r"(?<=\X)b",
        r"(?=a\K)", r"(?<=a\K)", r"(?!(?:a\K))", r"(?=(?>a\K))", r"(?<1>a)",
        r"(?<x>a)(?<x>b)", r"(?'n'a)", r"a+{2}", r"a{2}{2}", r"a{65536}", r"{,2}",
        r"\p{Letter}", r"\p{digit}", r"\p{General_Category=L}", r"\e", r"[\X]",
    ]:
        t.check(["-Po", pattern, "-"], data, status=2)
    t.check(["-o", r"a{100000}", "-"], data, status=1)
    # Variable-width lookbehind scans a bounded suffix even on a long line.
    t.check(["-Pbo", r"(?<=a{1,3})b", "-"], "b" * 4000 + "ab\n", output=b"4001:b\n")
    scalars = "é١７ＡⅢ②\u0301\u200b\u200c\u200d\u203f\u0903⅓Ⅰλόγος🄰😀aaa\n"
    for name in ("alpha", "alnum", "word", "digit", "graph", "upper", "lower", "space",
                 "punct", "print", "blank", "cntrl", "xdigit", "ascii"):
        t.check(["-Pbo", "[[:" + name + ":]]+", "-"], scalars)
    for pattern in [r"\w+", r"\b\w+", r"\p{Greek}+", r"\p{Script=Greek}",
                    r"\P{Greek}", r"\p{Alphabetic}", r"\p{L}", r"\p{Nd}"]:
        for mode in ["-P", "--engine=auto"]:
            t.check([mode, "-bo", pattern, "-"], scalars)
    clusters = "e\u0301_💁🏽‍♀️🇧🇪🇺🇸🇬🇧🇬👩‍👧‍👧 각 a\u200db\n"
    for args in [["-Pbo"], ["--engine=auto", "-o"], ["-Po", "--no-unicode"]]:
        t.check([*args, r"\X", "-"], clusters)
    t.check(["-UPa", "--json", r"\X", "-"], "a\r\nb\rc\n" + clusters)
    t.check(["-Po", r"\X", "-"], b"a\x80_\xc0\xc1bc\n", output=b"a\n_\nb\nc\n")


def grapheme_conformance(t, path):
    """Compare directly with Unicode 17, including Indic conjuncts."""
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != "e2d134d2c52919bace503ebb6a551c1855fe1a1faec18478c78fff254a1793ec":
        raise ValueError("expected Unicode 17.0.0 auxiliary/GraphemeBreakTest.txt")
    cases = []
    for line in raw.decode().splitlines():
        spec = line.partition("#")[0].strip()
        if spec:
            cases.append(["".join(chr(int(item, 16)) for item in cluster.replace("×", "").split())
                          for cluster in spec.split("÷") if cluster.strip()])
    # The separator is absent from every test and unconditionally breaks
    # clusters in both directions, even when adjacent to CR or LF.
    separator = "\x01"
    assert cases and not any(separator in "".join(case) for case in cases)
    data = separator.join("".join(case) for case in cases).encode()
    result = t.run(t.tool, ["-UPa", "--json", r"\X", "-"], data, {})
    if result.returncode or result.stderr:
        raise RuntimeError(f"grapheme search failed with {result.returncode}, {result.stderr!r}")
    actual = [[]]
    for event in json_records(result.stdout):
        if event["type"] == "match":
            for span in event["data"]["submatches"]:
                cluster = span["match"]["text"]
                if cluster == separator:
                    actual.append([])
                else:
                    actual[-1].append(cluster)
    if len(actual) != len(cases):
        raise ValueError(f"expected {len(cases)} grapheme cases, saw {len(actual)}")
    for expected, observed in zip(cases, actual):
        t.count += 1
        if observed != expected:
            t.bad += 1
            print(f"FAIL expected graphemes {expected!a}, got {observed!a}")


def unicode_properties(t):
    data = ("Alpha βήτα Здравей café あいう 世界 λ🔥🙂\nK K Σ ς σ ǅ Ǆ ǆ é e\u0301\n"
            "$€#\t42 १२ １２٣! []- — _ 中 一 っ ァ ٠١ 😃\n")
    for name in [
        "Greek", "Script=Latin", "sc=Grek", "Script_Extensions=Hira", "scx=Katakana",
        "Han", "Cyrillic", "Alphabetic", "Uppercase_Letter", "General_Category=Ll",
        "L&", "Nd", "Mn", "Pc", "Sc", "So", "XID_Start", "Emoji",
        "Extended_Pictographic", "Math", "White_Space", "ASCII", "Any", "^Greek",
    ]:
        t.check(["-bo", "\\p{" + name + "}+", "-"], data)
    for pattern in [
        r"\P{Greek}+", r"[a-z&&[^aeiou]]+", r"[a-z--m-p]+", r"[ab~~bc]",
        r"[\pL&&\p{Greek}]+", r"[\pL--\p{Greek}]+", r"[[A-Za-z]--[abc]]",
        r"[[:alpha:]&&[^a-z]]", r"[a[b]c]", r"[\d-\w]", r"[]a]", r"[-a-z]",
        r"\b", r"\B", r"(?i)k", r"(?i)Σ", r"(?i)[a-z]+",
    ]:
        t.check(["-bo", pattern, "-"], data)
    for flags, pattern in [([], r"\p{unknown_property}"), ([], "[z-a]"),
                           ([], "[a-\\d]"), (["--no-unicode"], r"\pL")]:
        t.check([*flags, pattern, "-"], data, status=2)


def byte_modes(t):
    broken = (b"\x80a!\na\x80\x80!\nx\xffy\n\x80\xc1\n\xff!\n!\x80!\n"
              + b"\xe2\x82a\na\xc0\x80!\n\xffx\n" + "éxé! λ α\n".encode())
    for pattern in [r"\b", r"\B", r"(?-u:.)\w", r"(?-u:.)\W"]:
        for opts in [[], ["-P"]]:
            t.check(["-abo", *opts, pattern, "-"], broken)
    for pattern in [r".\w", r"(?-u:.)\w", r".\W", r".\h", r".\s", r".\b"]:
        t.check(["-Pabo", "--no-unicode", pattern, "-"], broken)
    data = b"alpha_\n\x80_\xa0\xc0\x80!\n \x00\x7f\n\xff\n" + "ééÉ à Áλ αλ€ ☕👁‍⭐\n12١٢ φΣς 😀\n".encode()
    for pattern in [
        r"\xE9", r"\u00E9", r"\x{E9}+", r"\x{03BB}", r"\u03BB", r"\U0001F600",
        r"é+", r"(?i)é", r"(?-u:é+)", r"\xFF", r"[\x80-\xff]+", r"\w+", r".+",
        r"(?u:\w+)", r"(?-u:\u00FF)", r"(?-u:\x{FF})", r"(?-u:\xC3\xA9)",
    ]:
        for flags in [[], ["--no-unicode"], ["-P", "--no-unicode"]]:
            t.check(["-abo", *flags, pattern, "-"], data)
    for pattern in [r"[é]", r"[À-ÿ]", r"[\x{E9}]", r"[\u03BB]", r"(?-u:[é])"]:
        t.check(["-ao", "--no-unicode", pattern, "-"], data, status=2)
        t.check(["-Pabo", "--no-unicode", pattern, "-"], data)
    for pattern in [r"\h+", r"\H+", r"\W+", r"\V+", r"[λ]", r"[^λ]"]:
        t.check(["-Pabo", "--no-unicode", pattern, "-"], data)


def records(t):
    span = b"foo\nbar\nfoo\nbar\nfoo!\nfoo\nbar"
    for pattern in (r"oo\nba", r"foo\nbar\nfoo", r"foo\n", r"foo"):
        for flags in ("-n", "-c", "-onb", "--json", "--column", "-v", "-r XXX", "-m1"):
            t.check(["-U", *shlex.split(flags), pattern, "-"], span)
    t.check(["-U", "--multiline-dotall", "foo.*bar", "-"], span)
    for pattern in [r"foo", r"foo\s*", r"\b", r"\W", r"[^z]oo"]:
        for flags in [["-c"], ["--count-matches"], ["-m1", "-o"]]:
            t.check(["-U", *flags, pattern, "-"], b"foo foo!\nfoo\nbar\nfoo foo")
    for args in ("--crlf -n 'foo$'", "--crlf -bno 'foo'", "--crlf '^$'"):
        t.check(args, b"foo\r\n\r\nbar\nfoo\r\nfoo")
    crlf = b"foo\r\nfoo\nfoo\rfoo\r\nbar\n\r\nlast\r"
    for args in ["-c foo", "-l foo", "-n .", "-on foo", "-on .", "-n 'last$'",
                 "--color always foo", "--column foo", "--json foo", "-M4 foo",
                 "-M4 --max-columns-preview foo"]:
        t.check(["--crlf", *shlex.split(args), "-"], crlf)
    for pattern in [r"^foo", r"foo$", r".+$", r"\b", r"o*"]:
        t.check(["--crlf", "-nbo", pattern, "-"], crlf)
    for pattern in [r"\r", r"\s+", r"[^\n]"]:
        t.check(["--crlf", "-U", pattern, "-"], crlf)
        t.check(["--crlf", "-Uonb", pattern, "-"], crlf)
    for pattern in [r"foo\r", r"\r?$", r"[\r]"]:
        t.check(["--crlf", pattern, "-"], crlf, status=2)
    for args in ("--null-data -n foo", "--null-data -bon foo", "--null-data -c foo"):
        t.check(args, b"one\nfoo\x00foo foo\x00bar\x00foo")
    chunks = b"abc\nfoo\nbar\nfoo\nbar\nxx\nyy\nfoo\nbar\n"
    for pattern in [r"foo\nbar", r"foo\s*", r"\s", r"\n.", r"(?s).{3,12}"]:
        for flags in ["-n -C1 -v", "-n -A1 -v", "--column", "-o --column",
                      "--vimgrep", "-n -r XX", "-nbor X", "-n -r X -C1"]:
            t.check(["-U", *shlex.split(flags), pattern, "-"], chunks)
    for flags in ["-nr", "-nbor"]:
        for replacement in ["", "[$0]", "A\nB"]:
            t.check(["-U", flags, replacement, r"\n", "-"], chunks)
    nulls = b"alpha\nfoo\x00one foo foo\x00foo\x00bar\x00"
    for pattern in [r"\n", r"^foo$", r".+", r"\s", r"foo"]:
        for flags in ["-nbo", "-M2", "-M2 --max-columns-preview", "--json"]:
            t.check(["-U", "--null-data", *shlex.split(flags), pattern, "-"], nulls)
    for pattern in [r"\x00", r"[\0]", r"foo\0bar"]:
        t.check(["--null-data", "-U", pattern, "-"], nulls, status=2)
        t.check(["--null-data", "-UP", pattern, "-"], nulls, status=1)

    for encoding, raw, pattern in [
        ("auto", b"\xef\xbb\xbf" + "déjà".encode(), "déjà"),
        ("auto", "λ α\nλ\n".encode("utf-16"), "λ"),
        ("utf-16le", "foo λ\n".encode("utf-16le"), "λ"),
        ("utf-16be", "foo 🙂\n".encode("utf-16be"), "🙂"),
        ("windows-1252", b"price \x80\n", "€"),
        ("latin1", b"caf\xe9\n", "é"),
    ]:
        t.check(["-E", encoding, "-n", pattern, "-"], raw)
    for alias in ("ascii", "us-ascii", "iso-8859-1", "latin-1", "l1", "ibm819", "cp819",
                  "ansi_x3.4-1968", "x-cp1252", "cp1252", "windows-1252"):
        t.check(["-E", alias, "-bo", r"€|Ÿ|é", "-"], b"\xef\xbb\xbf\x80\x9f\xe9\n",
                output="0:€\n3:Ÿ\n5:é\n".encode())
    for encoding in ["utf-8", "cp1252", "utf-16be", "utf-16le", "auto"]:
        for mark, source in [(b"\xff\xfe", "utf-16le"), (b"\xfe\xff", "utf-16be")]:
            t.check(["-E", encoding, "--json", r"é|�", "-"],
                    mark + "abé 😀\nline\n".encode(source) + b"\xff")
    damaged = b"A\xe2\x82Z\xf0\x90\x80x\xc0\x80\xff\xffZ\n"
    t.check(["-E", "UTF8", "Z", "-"], damaged, output="A�Z�x����Z\n".encode())
    t.check(["-E", "none", "Z", "-"], damaged, output=damaged)
    t.check(["-E", "auto", "Z", "-"], damaged, output=damaged)
    t.check(["-E", "utf_8", "Z", "-"], damaged, status=2)
    t.check(["-E", "utf-8", "-c", "�", "-"], damaged * 100000, output=b"100000\n")

    for args in ("-a foo", "-n foo", "-c foo", "-v foo", "--binary foo", "--json foo"):
        t.check(args, b"foo\x00bar\nfoo\n")
    t.check("--json foo", b"foo\xff\n")
    t.put("binary/one", b"foo\n\x00bar\n")
    t.put("binary/two", b"bar\n\x00foo\n")
    t.put("binary/three", b"foo\x00bar\n")
    for flags in ("", "-c", "-l", "-o", "-n", "--binary", "-a", "-m1", "-v"):
        t.check(["--sort", "path", *shlex.split(flags), "foo", "binary"])
    # A match can straddle the existence probe or a full input chunk.
    for size in (4096, 1048576):
        name = f"long-{size}"
        t.put(name, b"x" * (size - 2) + b"unique\nnone\nunique")
        t.check(["-l", "unique", name], output=f"{name}\n".encode(), status=0)
        t.check(["-c", "unique", name], output=b"2\n", status=0)
        t.check(["-nbo", "unique", name])
        t.check(["-n", "-C1", "none", name])


def lz4_frame(raw):
    """Standard independent 64 KiB stored blocks, no optional checksums."""
    out = bytearray.fromhex("04224d18604082")
    for offset in range(0, len(raw), 65536):
        part = raw[offset:offset + 65536]
        out.extend((0x80000000 | len(part)).to_bytes(4, "little"))
        out.extend(part)
    out.extend(bytes(4))
    return bytes(out)


def archives(t):
    first, second = b"foo first\nno\n", b"line two\nfoo again\n"
    for suffix, encode in [
        ("gz", gzip.compress), ("bz2", bz2.compress), ("xz", lzma.compress),
        ("lz4", lz4_frame), ("zst", zstd.compress),
    ]:
        raw = encode(first)
        pair = raw + encode(second)
        name = "compressed." + suffix
        t.put(name, pair)
        t.check(["-z", "foo", name], status=0, output=b"foo first\nfoo again\n")
        t.check(["-zc", "foo", name], status=0, output=b"2\n")
        t.check("-z foo -", pair, status=0, output=b"foo first\nfoo again\n")
        t.put("no-extension", raw)
        t.check("-z foo no-extension", status=0, output=b"foo first\n")
        t.put("wrong-extension." + ("zst" if suffix == "gz" else "gz"), raw)
        t.check(["-z", "foo", "wrong-extension." + ("zst" if suffix == "gz" else "gz")],
                status=0, output=b"foo first\n")
        t.put(name, raw[:-4])
        t.check(["-z", "foo", name], status=2,
                output=b"foo first\n" if suffix == "gz" else b"")
        t.put(name, raw[:6])
        t.check(["-z", "foo", name], status=2, output=b"")
        t.put(name, raw + b"junk")
        t.check(["-z", "foo", name], status=0 if suffix == "bz2" else 2)
        t.put(name, first)
        t.check(["-z", "foo", name], status=2, output=b"")
        t.put(name, encode(b"foo\n" * 32768) + encode(b"foo\n" * 32769))
        t.check(["-zc", "foo", name], status=0, output=b"65537\n")
    # A compressed, checksummed LZ4 block produced by the lz4 CLI from
    # b"foo foo foo\n" repeated 256 times. No encoder is needed by the suite.
    t.put("packed.lz4", bytes.fromhex(
        "04224d186440a72300000043666f6f200400130a08000010000f0c00ffff"
        "ffffffffffffffffffdc5020666f6f0a000000001befa3a8"
    ))
    t.check("-zc foo packed.lz4", status=0, output=b"256\n")
    t.check("-zc foo one.txt", status=0, output=b"3\n")


def directories(t):
    t.put("tree/.git/info/exclude", "vcs.txt\n")
    t.put("tree/.gitignore", "*.skip\n*.no\n!yes.no\n")
    t.put("tree/.ignore", "*.log\nsecret/\n")
    t.put("tree/.rgignore", "scratch*\n")
    t.put("tree/src/.ignore", "no.py\n")
    t.put("rules", "readme*.TXT\ntree/site/*.md\n")
    for name in [
        "foo.py", "lib.rs", "readme.txt", "readme.TXT", "src/main.py", "src/no.py",
        "src/.env", "src/c/main.c", "src/.secret/example.py", "secret/private.txt",
        ".hide.txt", ".secret/data.txt", "options.json", "ignored.skip", "yes.no",
        "other.no", "app.log", "scratch.txt", "vcs.txt", "site/index.md", "site/info.md",
        "site/Makefile", "site/😊.md", "other/star*file", "other/empty",
    ]:
        t.put("tree/" + name, "" if name.endswith("empty") else name + "\nfoo foo\nbar\n")
    t.put("tree/src/hello.py", "hello world\n")
    t.put("tree/src/long.txt", "foo\n" + "a" * 5000)
    t.put("extra/example.txt", "foo\n")
    (t.root / "tree/link.txt").symlink_to("foo.py")
    (t.root / "tree/to-extra").symlink_to("../extra")
    for spec in [
        "", "-u", "-uu", "-.", "-d0", "-d1", "-d2", "-L", "--max-filesize=1K",
        "-g*.txt", "-g*.log", "-g*.skip", "-g*.py", "-gsrc/*.py", "-gtree/src/*.py",
        "-g**/src/*.py", "-g!*.txt", "-g!site/", "-g{*.py,*.rs}", "--iglob=*.TXT",
        "--glob-case-insensitive -g*.TXT", "-g*.py -g!main.py", "-g!*.txt -tpy",
        "-tpy -g*.rs", "-tpy -g!main.py", "-Tpy -g*.py", "-tpy", "-trust", "-tall",
        "-Tpy", "-ttxt", "-tpy -trust", "--type-clear=py --type-add=py:*.txt -tpy",
        "--type-add=custom:include:py,rust -tcustom", "--ignore-file rules",
        "--ignore-file rules --ignore-file-case-insensitive", "--ignore-file rules --no-ignore-files",
        "--no-ignore-vcs", "--no-ignore-dot", "--no-ignore-exclude", "--no-ignore-global",
        "--no-require-git", "--no-ignore-parent", "--one-file-system",
    ]:
        t.check(["--files", *shlex.split(spec), "tree"], sep=b"\n")
    t.check("--type-list")
    for args in ["--files", "--files -0", "--files --path-separator=_", "foo", "-l foo",
                 "-c foo", "-n foo", "--files-without-match foo", "-j4 -Hn foo"]:
        for order in ["--sort", "--sortr"]:
            t.check([order, "path", *shlex.split(args), "tree"])
    for args in ["-l foo", "-c foo", "-l0 foo", "-n foo", "-c --include-zero foo",
                 "-j4 -g*.py foo", "foo", "--files-without-match foo", "--files"]:
        t.check([*shlex.split(args), "tree"], sep=b"\0" if "-l0" in args else b"\n")
    # No path and /dev/null mean recursive search with implicit relative names.
    t.check("--files --sort path -tpy")
    t.check("-j2 -tpy foo", sep=b"\n")


def path_order_and_errors(t):
    """Path sorting descends by component. Time sorting spans all roots."""
    files = ["z/b.txt", "z/a.txt", "b/b.txt", "b/a.txt", "x.txt", "a.txt",
             "z/b/c.txt", "z/bb", "z/a.abc", "z/b!", "z/b-.txt", "z/b/skip"]
    for name in files:
        t.put("ordered/" + name, "hello\n")
    roots = ["ordered/" + name for name in ["x.txt", "z", "a.txt", "b"]]
    for equal in (True, False):
        for i, name in enumerate(files):
            timestamp = 1_700_000_000 + (0 if equal else (5 * i + 2) % len(files))
            os.utime(t.root / "ordered" / name, (timestamp, timestamp))
        for direction in ["--sort", "--sortr"]:
            for mode in ["path", "modified", "created", "accessed"]:
                t.check(["--files", direction, mode, *roots], status=0)
                if mode != "accessed":
                    t.check(["-j4", "-l", "hello", direction, mode, *roots], status=0)

    # --follow reports loops and dangling links without losing good siblings.
    for folder in ["alpha", "beta", "gamma"]:
        t.put(f"following/{folder}/before", "needle\n")
        t.put(f"following/{folder}/after", "needle\n")
    for target in ["missing", "..", "link"]:
        link = t.root / "following/beta/link"
        link.symlink_to(target)
        for order in [[], ["--sort", "path"]]:
            for flags in [["--files"], ["--files", "--no-messages"], ["-l", "needle"],
                          ["-q", "absent"]]:
                t.check(["-j4", "-L", *flags, *order, "following"], status=2,
                        sep=None if order else b"\n")
        t.check(["--files", "following/beta/link", "ordered/x.txt"], status=2 if target != ".." else 0,
                sep=b"\n")
        link.unlink()
    t.check("--files -q missing ordered/a.txt", status=0)
    t.check("--files -q ordered/a.txt missing", status=0)
    t.check("--files -q -g '*.py' ordered tree", status=0)


def threaded(t):
    """Exercise parallel walk, publication and cancellation under sanitizers."""
    terms = [f"key_{i:03d}" for i in range(200)]
    t.put("terms", "\n".join(terms) + "\n")
    t.put("parallel/.gitignore", "*.bak\n")
    t.put("parallel/.git/info/exclude", "")
    for i in range(12):
        folder = f"parallel/group{i:02d}/sub{i % 4}"
        for j in range(6):
            key = terms[(i * 6 + j) % len(terms)]
            row = f"{key} {key}\nhello world\n".encode()
            data = row * (j + 1)
            if j == 1:
                t.put(f"parallel/root{i:02d}.txt", data)
                t.put(f"{folder}/zip.zst", zstd.compress(data))
                t.put(f"{folder}/zip.gz", gzip.compress(data, mtime=0))
                t.put(f"{folder}/skip.bak", data)
            if j == 5:
                data += b"a!b?" * 32768 + b"\n" + row
            t.put(f"{folder}/file{j:02d}.txt", data)
    for args in ["--files", "--files --sort path", "--files -g '*.txt'", "-n hello",
                 "-c -P '(\\w+)\\s+\\1\\b'", "-l hello", "-q hello", "-q absent",
                 "-m1 -c hello", "-c --sort path hello", "-Fc -f terms", "-zc hello",
                 "-c -P '(?|(\\w+)|(\\d+))\\s+\\1'"]:
        t.check(["-j8", *shlex.split(args), "parallel"], sep=None if "--sort" in args else b"\n")


def alternatives(t):
    """Match overlapping alternatives, preferring the earliest declared tie."""
    words = ["abcd", "a", "ab", "b", "bc", "abcd", "aba", "αβγ", "α", "λ42", "λ"]
    words += [f"group{i:03d}tail" for i in range(240)]
    lines = "none\nabcd aba\nabcde b aba\nλ42 αβγ α\ngroup002tail group217tail\n"
    t.put("dictionary", "\n".join(words) + "\n")
    t.put("dict-with-empty", "\n".join(words[:4] + [""] + words[4:]) + "\n")
    t.put("literal-set", "\n".join(words + ["^one$", "*.[0-9]", ".+(extra)"]) + "\n")
    t.put("lookup/one/a.dat", lines)
    t.put("lookup/two/b.dat", lines[::-1])
    t.put("lookup/three/c.dat", lines)
    for mode in [
        ["-F", "-f", "dictionary"], ["-f", "dictionary"], ["|".join(words)],
        ["-f", "dict-with-empty"], ["-F", "-f", "literal-set"],
    ]:
        for flags in [[], ["-nbo"], ["-c"], ["-r", "[$0]"], ["--json"]]:
            t.check([*flags, *mode, "-"], lines + "^one$ *.[0-9] .+(extra)\n")
    t.check(["-Fo", "-f", "dictionary", "-"], "abcd abc ab b\n",
            output=b"abcd\na\nb\na\nb\nb\n")
    t.check(["-j4", "-c", "-F", "-f", "dictionary", "lookup"], sep=b"\n")
    t.check(["-j3", "-bo", "-F", "-f", "dictionary", "--sort", "path", "lookup"])
    t.check(["-j3", "-bo", "-F", "-f", "dictionary", "lookup/one/a.dat", "lookup/two/b.dat"])
    # Enough distinct byte columns and states to exercise sparse transitions.
    rng = random.Random(938733)
    alphabet = "abcdefghijklmnopqrstuvxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!~_"
    big = ["".join(rng.choices(alphabet, k=24)) for _ in range(3500)]
    t.put("many-patterns", "\n".join(big) + "\n")
    t.check(["-Fc", "-f", "many-patterns", "-"], "\n".join(big[::500] + ["absent"]) + "\n",
            status=0, output=b"7\n")


def kernels(t):
    """Exercise the fast plans and the ordinary capture-aware interpreter."""
    rng = random.Random(412)
    records = [
        "fn emit_record(entry)", "fn emit_record_03(entry)", "λ == λ",
        "alpha alpha", "abc abc1", "class == class!", " x y  x ! ", " id=55",
    ]
    for _ in range(500):
        records.append("".join(rng.choices("abce12345xαΒ  😀\t! =.", k=rng.randrange(0, 140))))
    data = "\n".join(records).encode()
    for pattern in [
        "fn ", "fn |class |enum ", r"fn [a-z_]+\(", r"(?<=fn )[a-z_]+",
        r"fn [a-z_]+(?=\()", r"(\w+) == \1", r"\w{5}", r"[a-z]{10,100}",
        r"(\w+)\s+\1\b", r"([abc]+) +\1", r"([ab]+)\s+\1", r"[a-z]{3,5}c",
        r"[ab]+?ec", r"[^\s]{2,4}", r"[[:digit:]]{2}", r"(?<= )\w+(?=!)",
        r"\w+1", r"α[Β😀]+", r"[ab]+a", r"([ab]+)aa\1",
        r"(\w+)[α ]+\1\b", r"([\w]+)[^a-zA-Z0-9_]+\1\b", r"(\w+?)[.!]+\1\b",
    ]:
        for opt in ("-P", "-Pc", "-Pbo"):
            t.check([opt, pattern, "-"], data)
    # Probe bitmaps at both register and whole-block boundaries. A matching
    # run may end after any block, including the final partial one.
    starts = [0, 1, 15, 16, 17, 31, 32, 33, 62, 63, 64, 65, 126, 127, 128, 129]
    for minimum in [1, 2, 5, 15, 16, 17, 31, 32, 33, 63, 64, 65]:
        runs = ["!" * start + "x" * width + "." for start in starts
                for width in [minimum - 1, minimum, minimum + 1]]
        t.check(["-P", f"[a-z]{{{minimum},80}}", "-"], "\n".join(runs))
    pairs = [
        "a" * start + gap + "a" * width
        for start in starts for gap in [" ", " " * 64, " " * 127, "λ", "λ!" * 4]
        for width in [1, 16, 63, 64, 65, 128]
    ]
    for pattern in [r"(\w+)\s+\1\b", r"(\w+)\W+\1\b", r"(\w+)[λ!]+\1\b"]:
        t.check(["-P", pattern, "-"], "\n".join(pairs))
    # A long almost-overlap forces many candidate prefixes to agree up to
    # the last few bytes. Both scalar and multibyte separators are possible.
    for base, last, different in [("a", "b", "c"), ("α", "β", "γ")]:
        left = base * 510 + different + last
        right = base * 256 + last * 256
        match = left + "#" + left
        data = f"{left}#{right}\n{match}\n"
        for separator in ["#", "[#λ]+"]:
            t.check(["-P", r"(\w+)" + separator + r"\1", "-"], data, status=0,
                    output=(match + "\n").encode())
    for size in [1, 2, 3, 5, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129]:
        needle = bytes(rng.choices(b"ab= ", k=size))
        offsets = [0, 1, 15, 16, 17, 63, 64, 65, 1001]
        text = b"\n".join(b"x" * i + needle + b"!" for i in offsets)
        t.check(["-Fc", needle.decode(), "-"], text, status=0, output=b"9\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--grapheme-tests", type=Path, help="Unicode 17 GraphemeBreakTest.txt")
    options = parser.parse_args()
    scratch = Path(__file__).resolve().parents[3] / "build" / "blood"
    scratch.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="cgrep-test-", dir=scratch) as root:
        suite = Suite(options.bin.resolve(), options.reference.resolve(), Path(root))
        for section in (lines, regex, extended_regex, unicode_properties, byte_modes, records,
                        archives, directories, path_order_and_errors, threaded, alternatives, kernels):
            section(suite)
        if options.grapheme_tests:
            grapheme_conformance(suite, options.grapheme_tests)
        print(f"cgrep passed {suite.count - suite.bad}/{suite.count} cases")
        raise SystemExit(bool(suite.bad))


if __name__ == "__main__":
    main()
