"""Read pinned One True AWK data tables without executing the shell drivers.

The caller verifies all seven files against DIGEST before passing the bytes
to cases(). Each row produces only AWK source, stdin bytes and a byte-exact
expectation. Run the interpreter with -safe and an isolated environment.
"""

import codecs
import json
import re
from typing import NamedTuple


DIGEST = "0280ea42c325dd1514600b7ecacef8b82e0665d7e32b9f0b2d492e14b4bb09ba"
COUNTS = {"T.re": 301, "T.utfre": 194, "T.sub": 140, "T.utf8bad": 30,
          "T.expr": 114, "T.utf": 106, "T.int-expr": 37}


class Case(NamedTuple):
    source: str
    data: bytes
    expected: bytes
    reference_error: bool = False


def rows(data):
    table = data.split(b"<<\\!!!!\n", 1)[1].split(b"\n!!!!", 1)[0]
    return table.decode("utf-8").split("\n")


def patterns(data, substitution):
    # A blank column inherits the previous entry. Two quote marks
    # explicitly clear it. T.sub contains some partial update rows.
    columns = 5 if substitution else 3
    previous = [""] * columns
    for line in rows(data):
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        for i, field in enumerate(fields[:columns]):
            if field:
                previous[i] = "" if field == '""' else field
        if len(fields) < columns:
            continue
        pattern, operand, text, *output = previous
        stdin = (text + "\n").encode()
        if substitution:
            args = "/" + pattern + "/," + json.dumps(operand, ensure_ascii=False)
            source = "{s=$0;t=$0;sub(" + args + ",s);gsub(" + args + ",t);print s;print t}"
            yield Case(source, stdin, ("\n".join(output) + "\n").encode())
        else:
            if operand not in {"~", "!~"}:
                raise ValueError("expected ~ or !~ in an AWK regular expression table")
            source = "{print ($0 " + operand + " /" + pattern + "/)}"
            # bawk 0.1.1 rejects an unpaired right parenthesis.
            yield Case(source, stdin, b"1\n", pattern == "...)")


def malformed_utf8(data):
    for line in data.split(b"\n"):
        match = re.match(rb"^chk\s+'([^']*)'\s+'([^']*)'\s+'([^']*)'", line)
        if match:
            raw, expression, expected = match.groups()
            stdin = codecs.escape_decode(raw)[0] + b"\n"
            yield Case('{printf "%s", ' + expression.decode() + "}", stdin, expected)


def expressions(data, labelled):
    source = ""
    for line in rows(data):
        if line.startswith("try "):
            # T.utf inserts a short label before each program.
            source = line.split(" ", 2 if labelled else 1)[-1]
        elif not line:
            source = ""
        elif source and not line.startswith("#"):
            *fields, output = line.split("\t")
            if not fields:
                raise ValueError("missing data column in an AWK expression table")
            stdin = ("\t".join(fields) + "\n").encode()
            expected = (b"" if output == '""' else
                        (output.replace(r"\n", "\n").replace(r"\t", "\t") + "\n").encode())
            # The upstream table uses the j integer length modifier, which
            # macOS AWK accepts and bawk 0.1.1 rejects.
            yield Case(source, stdin, expected, "%jd" in source or "%jx" in source)


def intervals(data):
    table = data.split(b"cat << \\EOF > foo.in\n", 1)[1].split(b"\nEOF", 1)[0]
    for line in table.split(b"\n"):
        if not line:
            continue
        text, output = line.split(b"\t")
        if text == b"pat":
            source = "{print ($0 ~ " + json.dumps(output.decode()) + ")}"
        else:
            yield Case(source, text + b"\n", output + b"\n")


def cases(corpus):
    for name, count in COUNTS.items():
        data = corpus[name]
        if name == "T.utf8bad":
            examples = malformed_utf8(data)
        elif name in {"T.expr", "T.utf"}:
            examples = expressions(data, name == "T.utf")
        elif name == "T.int-expr":
            examples = intervals(data)
        else:
            examples = patterns(data, name == "T.sub")
        examples = list(examples)
        if len(examples) != count:
            raise ValueError(f"{name} produced {len(examples)} cases, expected {count}")
        for index, case in enumerate(examples, 1):
            args = ["-safe"]
            if name in {"T.expr", "T.utf"}:
                args.extend(["-F", r"\t"])
            args.extend(["--", case.source])
            yield f"{name} case {index}", args, case
