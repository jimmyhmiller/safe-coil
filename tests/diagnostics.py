#!/usr/bin/env python3
"""Check what Safe Coil's diagnostics say, beyond which programs it refuses.

Every record must agree with the terminal output, down to the `-->` line.
The cases cover malformed macro calls, naming the linear binding that is
dropped, byte columns and multi-line ranges, escaping in JSON and following
a suggested fix. COIL names the compiler to use.
"""
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FINAL = "error: compilation failed: checker reported error(s) above"


def check(directory, name, source):
    path = Path(directory) / f"{name}.coil"
    path.write_text(source)
    cmd = [os.environ.get("COIL", "coil"), "check", str(path), "--use", "safe.check",
           "--lint-param", "safe.diagnostics=json"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=300)
    records = [json.loads(line) for line in r.stdout.splitlines()]
    return path, r, records


# The first line of a Safe Coil error. A report reads `error[S0001]: MESSAGE`;
# a definition macro that stops (diag/abort!) cannot give Coil a code, and
# reads `error: MESSAGE [S0716]`.
SAFE_ERROR = re.compile(r"^error(\[S[0-9]{4}\]: .*|: .* \[S[0-9]{4}\])$")


def safe_errors(text):
    return [line for line in text.splitlines() if SAFE_ERROR.match(line)]


def agree(path, r, records):
    """The terminal says each record: its header, each related place's text
    beside its place (or as a note when it has none), its help, and the
    `-->` of its primary span; and nothing else but the line that ends a
    failed check."""
    blocks = re.split(r"^(?=error[:\[])", r.stderr, flags=re.M)
    blocks = [b for b in blocks if b.strip() and b.rstrip() != FINAL]
    if len(blocks) != len(records):
        return f"{len(records)} records, {len(blocks)} errors"
    for d, block in zip(records, blocks):
        lines = block.splitlines()
        message, code = one_line(d["message"]), d["code"]
        if lines[0] == f"error[{code}]: {message}":
            # drawn by Coil's report-detailed: each text beside its place
            for label in d["related"]:
                text = one_line(label["message"])
                if label["span"] is None:
                    if f"= note: {text}" not in [line.strip() for line in lines]:
                        return f"{code}: no note {text!r}"
                elif not any(line.endswith(" " + text) for line in lines[1:]):
                    return f"{code}: label {text!r} not shown"
            if d.get("label") and not any(line.endswith(" " + one_line(d["label"])) for line in lines[1:]):
                return f"{code}: primary label {d['label']!r} not shown"
            if f"= help: {one_line(d['help'])}" not in [line.strip() for line in lines]:
                return f"{code}: help not shown"
        elif lines[0] == f"error: {message} [{code}]":
            # stopped by `error`: its notes and help as text, then Coil's frame
            notes = [line for line in lines if line.startswith("  = note: ")]
            if len(notes) != len(d["related"]):
                return f"{code}: {len(notes)} notes for {len(d['related'])} related places"
            for note, label in zip(notes, d["related"]):
                span = label["span"]
                if note != f"  = note: {label['message']} ({span['file']}:{span['line']}:{span['column']})":
                    return f"{code}: note {note!r}"
            if f"  = help: {one_line(d['help'])}" not in lines:
                return f"{code}: help not shown"
        else:
            return f"header {lines[0]!r} for {code}"
        where = next((line.strip() for line in lines if line.lstrip().startswith("--> ")), None)
        p = d["primary"]
        if p and where != f"--> {p['file']}:{p['line']}:{p['column']}":
            return f"{code}: terminal at {where!r}, record at {p}"
    return None


def one_line(s):
    return "".join(" " if ord(c) < 32 else c for c in s)


def program(module, body, imports='(import "safe.core" :use [Linear destroy])'):
    return f"(module {module})\n{imports}\n{body}\n"


# ---- malformed macro calls ------------------------------------------------------

MACRO_PRELUDE = '''(import "safe.fn" :use [deffn lambda lambda-own lambda-once])
(import "safe.core" :use [each each-mut])
(import "safe.par" :use [par])
(import "safe.thread" :use [spawn])
(import "safe.maybe" :use [if-found when-found if-found-mut])
(import "safe.map" :use [each-entry])
(import "safe.view" :use [defsubscript defview])'''

# Each expression is used where an i64 is expected. The record is located at
# the part that is wrong, and the rest of the program still checks.
EXPRESSIONS = [
    ("(lambda Step [] [x y] x)", "S0707", "(lambda Step [] [x y] x)"),
    ("(lambda Step [] [] 1)", "S0707", "(lambda Step [] [] 1)"),
    ("(lambda Step [q] [x] x)", "S0705", "q"),
    ("(lambda Step [] x x)", "S0703", "x x)"),
    ("(lambda-own Step [4] [x] x)", "S0704", "4"),
    ("(lambda-once Step [4] [x] x)", "S0704", "4"),
    ("(lambda NotDefined [] [] 1)", "S0728", "(lambda NotDefined [] [] 1)"),
    ("(lambda i64 [] [x] 0)", "S0728", "(lambda i64 [] [x] 0)"),
    ("(par 1 2)", "S0710", "(par 1 2)"),
    ("(spawn 1)", "S0711", "1)"),
    ("(each [x] x)", "S0716", "[x]"),
    ("(each-mut [x] x)", "S0717", "[x]"),
    ("(each-entry [x] x)", "S0712", "[x]"),
    ("(if-found [x] 1 0)", "S0713", "[x]"),
    ("(when-found [x] 1)", "S0714", "[x]"),
    ("(if-found-mut [x] 1 0)", "S0715", "[x]"),
]

# A definition that cannot expand stops the compiler: a stand-in would make
# every later use of its name an error. Coil places that error at the
# definition, and a note gives the part that is wrong, if it is a part.
DEFINITIONS = [
    ("(deffn Abc i64 i64)", "S0701", None),
    ("(deffn Abc [] (ref i64))", "S0702", "(ref i64)"),
    ("(deffn Step2 [] [])", "S0726", "[])"),
    ("(defview Thing [n])", "S0722", "n]"),
    ("(defsubscript Wrong [] (-> i64) (yield 3))", "S0718", "(-> i64)"),
    ("(defsubscript Wrong [] (-> (ref i64)) (yield 1) (yield 3))", "S0719", "(yield 3)"),
    ("(defsubscript Wrong [] (-> (ref i64)) 0)", "S0720", "Wrong"),
    ("(defsubscript Wrong [] (-> (ref i64)) (yield))", "S0725", "(yield)"),
    ("(defsubscript Wrong [] (-> (ref i64)) (yield 1 2))", "S0725", "(yield 1 2)"),
    ("(defsubscript Wrong [] [] )", "S0724", None),
]


def column_of(line, text):
    """Coil columns count UTF-8 bytes from 1."""
    return len(line[:line.index(text)].encode()) + 1


def macro_case(directory, i, expr, code, at, definition):
    if definition:
        source = program(f"diag.macro{i}", f"(deffn Step [i64] i64)\n{expr}\n(defn main [] (-> i64) 0)", MACRO_PRELUDE)
    else:
        source = program(f"diag.macro{i}",
                         f"(deffn Step [i64] i64)\n(defn main [] (-> i64) (let [y {expr}] 0))", MACRO_PRELUDE)
    path, r, records = check(directory, f"macro{i}", source)
    if r.returncode != 1:
        return f"{expr}: exit {r.returncode}\n{r.stderr}"
    problem = agree(path, r, records)
    if problem:
        return f"{expr}: {problem}\n{r.stderr}"
    if [d["code"] for d in records] != [code]:
        return f"{expr}: codes {[d['code'] for d in records]}, expected {code}"
    lines = source.splitlines()
    row = next(n for n, line in enumerate(lines) if expr in line)
    d = records[0]
    if definition:
        want = (row + 1, column_of(lines[row], expr))
        here = [label for label in d["related"] if label["role"] == "here"]
        if at is None:
            if here:
                return f"{expr}: unexpected note {here}"
        else:
            col = column_of(lines[row], expr) + len(expr[:expr.index(at)].encode())
            if [(h["span"]["line"], h["span"]["column"]) for h in here] != [(row + 1, col)]:
                return f"{expr}: note at {here}, expected {row + 1}:{col}"
    else:
        want = (row + 1, column_of(lines[row], expr) + len(expr[:expr.index(at)].encode()))
    if (d["primary"]["line"], d["primary"]["column"]) != want:
        return f"{expr}: primary {d['primary']}, expected {want}"
    return None


def given_to_generic(directory):
    """The stand-in for a closure that cannot be made still has the closure's
    type, so a function that requires the closure's trait accepts it."""
    body = '''(defn main [] (-> i64)
  (let [(mut g) (lambda Step [] [x y] x)
        (mut v) (Step-view-of (mut g))]
    (Step::run (mut v) 1)))'''
    path, r, records = check(directory, "generic", program("diag.generic", "(deffn Step [i64] i64)\n" + body, MACRO_PRELUDE))
    problem = agree(path, r, records)
    if problem or r.returncode != 1 or [d["code"] for d in records] != ["S0707"]:
        return f"generic: exit {r.returncode} {problem}\n{r.stderr}"
    return None


def several_in_one_pass(directory):
    """Expressions that cannot expand do not stop the compiler: each is said."""
    body = '''(deffn Add [] [i64] i64)
(defn adder [(n i64)] (-> (some Add)) n)
(defn main [] (-> i64)
  (let [y (lambda Add [] [x y] x)
        z (each [q] q)]
    (par 1 2)))'''
    path, r, records = check(directory, "several", program("diag.several", body, MACRO_PRELUDE))
    problem = agree(path, r, records)
    if problem:
        return f"several: {problem}\n{r.stderr}"
    codes = sorted(d["code"] for d in records)
    if r.returncode != 1 or codes != ["S0707", "S0708", "S0710", "S0716"]:
        return f"several: exit {r.returncode}, codes {codes}\n{r.stderr}"
    return None


# ---- which linear binding is dropped ------------------------------------------------

PASS = '''(defstruct Pass :safe/ends "" [(id i64)])
(impl Drop Pass (drop [(p (mut Pass))] (-> void) 0))
(impl Linear Pass)
(defn open [] (-> Pass) (Pass :id 123))
(defn main [] (-> i64) (pick true))'''

# Each binding that may be dropped gives one drop record at its scope, and
# a record does not say which binding it is. Name one when it can be told.
DROPS = [
    # (body, bindings named, candidates of an unnamed one)
    ("(let [one (open) two (open)] (destroy one) 0)", ["two"], []),
    ("(let [one (open) two (open)] 0)", ["one", "two"], []),
    ("(let [one (open) two (open)] (if c (destroy one) (destroy two)) 0)", ["one", "two"], []),
    ("(let [one (open) two (open)] (if c (destroy one) 0) 0)", ["one", "two"], []),
    ("(let [one (open) two (open)] (destroy one) (if c (destroy two) 0) 0)", [], ["one", "two"]),
]


def drop_case(directory, i, body, named, candidates):
    source = program(f"diag.drops{i}", PASS + f"\n(defn pick [(c bool)] (-> i64)\n  {body})")
    path, r, records = check(directory, f"drops{i}", source)
    problem = agree(path, r, records)
    if problem or r.returncode != 1:
        return f"{body}: exit {r.returncode} {problem}\n{r.stderr}"
    if any(d["code"] != "S0601" for d in records):
        return f"{body}: codes {[d['code'] for d in records]}"
    got = sorted(d["details"]["binding"] for d in records if "binding" in d["details"])
    unnamed = [d for d in records if "binding" not in d["details"]]
    if got != named:
        return f"{body}: named {got}, expected {named}"
    if candidates:
        if len(unnamed) != 1 or [n["message"].split("`")[1] for n in unnamed[0]["related"]] != candidates:
            return f"{body}: expected one record with candidates {candidates}, got {unnamed}"
    elif unnamed:
        return f"{body}: unexpected unnamed record {unnamed}"
    for d in records:
        if "binding" in d["details"]:
            line = source.splitlines()[d["primary"]["line"] - 1]
            if line[d["primary"]["column"] - 1:d["primary"]["end_column"] - 1] != d["details"]["binding"]:
                return f"{body}: {d['details']['binding']} not at its binder: {d['primary']}"
    return None


def suggested_fix(directory):
    """Doing what the help says for a named binding makes the program check."""
    body = "(let [one (open) two (open)] (destroy one) 0)"
    source = program("diag.fix", PASS + f"\n(defn pick [(c bool)] (-> i64)\n  {body})")
    _, r, records = check(directory, "fix", source)
    if [d["details"].get("binding") for d in records] != ["two"] or "consume `two`" not in records[0]["help"]:
        return f"fix: unexpected {records}"
    fixed = source.replace("(destroy one) 0)", "(destroy one) (destroy two) 0)")
    _, r, records = check(directory, "fix", fixed)
    if r.returncode != 0 or records:
        return f"fix: following the help still fails\n{r.stderr}"
    return None


# ---- positions and text ---------------------------------------------------------------

MIXED = '''(module diag.mixed)
(import "safe.core" :use [Linear])
(import "safe.vec" :use [Vec])
(import "coil.primitive" :use [load])
(defstruct Pass :safe/ends "call \\"rédeem\\" with \\\\pass\\nexactly\\tonce" [(id i64)])
(impl Drop Pass (drop [(p (mut Pass))] (-> void) 0))
(impl Linear Pass)
(defn open [] (-> Pass) (Pass :id 123))
(defn main [] (-> i64)
  (let [pass (open) (mut xs) (Vec::new [i64])]
    (Vec::push! (mut xs) 1)
    (let [value (Vec::at
                  xs 0)]
      (do "café" (Vec::push! (mut xs) 1))
      (load value))))
'''


def positions_and_text(directory):
    path, r, records = check(directory, "mixed", MIXED)
    problem = agree(path, r, records)
    if problem:
        return f"mixed: {problem}\n{r.stderr}"
    by_code = {d["code"]: d for d in records}
    if r.returncode != 1 or sorted(by_code) != ["S0001", "S0601"]:
        return f"mixed: exit {r.returncode}, codes {sorted(by_code)}"
    # JSON keeps the hint as written; the terminal keeps it on one line
    hint = 'call "rédeem" with \\pass\nexactly\tonce'
    if by_code["S0601"]["help"] != hint:
        return f"mixed: help {by_code['S0601']['help']!r}"
    if not any(line.endswith('= help: call "rédeem" with \\pass exactly once') for line in r.stderr.splitlines()):
        return "mixed: the terminal help is not one line"
    lines = MIXED.splitlines()
    conflict = by_code["S0001"]
    p = conflict["primary"]
    row = next(i for i, line in enumerate(lines) if '"café"' in line)
    col = column_of(lines[row], "(mut xs)")
    if (p["line"], p["column"], p["end_line"], p["end_column"]) != (row + 1, col, row + 1, col + len("(mut xs)")):
        return f"mixed: byte columns {p}, expected {row + 1}:{col}"
    borrow = next(label["span"] for label in conflict["related"] if label["role"] == "borrow")
    # `(Vec::at` to the `)` after `xs 0`, on the next line; the end is exclusive
    start = next(i for i, line in enumerate(lines) if "(Vec::at" in line)
    want = (start + 1, column_of(lines[start], "(Vec::at"), start + 2, column_of(lines[start + 1], "0)") + 2)
    got = (borrow["line"], borrow["column"], borrow["end_line"], borrow["end_column"])
    if got != want:
        return f"mixed: multi-line range {got}, expected {want}"
    return None


def main():
    with tempfile.TemporaryDirectory() as directory:
        jobs = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for i, (expr, code, at) in enumerate(EXPRESSIONS):
                jobs.append(pool.submit(macro_case, directory, i, expr, code, at, False))
            for i, (expr, code, at) in enumerate(DEFINITIONS):
                jobs.append(pool.submit(macro_case, directory, len(EXPRESSIONS) + i, expr, code, at, True))
            for i, (body, named, candidates) in enumerate(DROPS):
                jobs.append(pool.submit(drop_case, directory, i, body, named, candidates))
            jobs.append(pool.submit(several_in_one_pass, directory))
            jobs.append(pool.submit(given_to_generic, directory))
            jobs.append(pool.submit(suggested_fix, directory))
            jobs.append(pool.submit(positions_and_text, directory))
            failures = [f for f in (j.result() for j in jobs) if f]
    for f in failures:
        print(f)
    print(f"{len(jobs) - len(failures)} of {len(jobs)} diagnostic checks passed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
