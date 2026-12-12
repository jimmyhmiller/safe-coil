#!/usr/bin/env python3
"""Check cjq against bjq and independent expected outputs on synthetic inputs."""

import argparse
import copy
import hashlib
import json
import random
import select
import subprocess
import tempfile
from pathlib import Path


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def logs(size):
    """Repeat shapes with ordinary variation and changes of order and type."""
    randomizer = random.Random(14)
    names = ["María", "Kai", "Nina \"B\"", "λ", "a\\b", "😀", "Tab\tUser", "", "Zane"]
    for i in range(size):
        row = {
            "id": i,
            "user": {"id": 7 * i, "name": randomizer.choice(names)},
            "status": randomizer.choice([200, 200, 201, 301, 400, 404, 500]),
            "path": f"/v2/item/{i}",
            "ms": randomizer.randrange(10000),
            "tags": ["daily", "a" if i % 3 else "b"],
        }
        if i % 7 == 4:
            row = dict(reversed(list(row.items())))
        if i % 19 == 7:
            del row["user"]["name"]
        if i % 29 == 13:
            row["ms"] = -i / 10
        if i % 997 == 0:
            yield b'{"status":500,"user":{"name":"first"},"user":{"name":"last"},"ms":null}'
        elif i % 457 == 25:
            yield json.dumps(row, indent=2).encode()
        else:
            yield encoded(row)


def filters():
    document = {
        "name": "Søren",
        "items": [{"a": 5, "b": "z"}, {"a": 2, "b": "m"}, {"a": 5, "b": "a"}],
        "m": {"c": 42, "a": 0, "b": 1},
        "user name": "quoted",
        "enabled": True,
    }
    for query in [
        ".", '.name, ."user name", .missing.deep, .["enabled"]', ".items[] | .b",
        ".items[1].a, .items[-1].b, .items[99], .items[-9]",
        ".items[0:2], .items[:1], .items[-2:], .items[1:-1]",
        ".items[0,2] | {b,a}", ".items[] | select(.a >= 4 and .b != null) | .b",
        ".items[] | select((.a < 5 or .b == \"z\") and .b != \"a\")",
        ".items | map(.a * 3 + 1)", ".items | map_values(.a)",
        ".items | group_by(.a) | map({a:.[0].a, size:length})",
        ".items | sort_by(.a,.b)", ".items | unique_by(.a)",
        ".items | min_by(.a), max_by(.a)", ".items | map(.a) | add",
        ".items | first, last, first(.[] | select(.a == 2)), last(.[])",
        "(.items | length) as $n | {n:$n, first:.items[0]}",
        ". as $root | .items[] | [$root.name,.a]",
        "reduce .items[] as $x (0; . + $x.a)",
        "foreach .items[] as $x (0; .+$x.a; {key:$x.b, sum:.})",
        "def twice(f): f|f; .items[0].a | twice(.+1)",
        "def shift($d): .+$d; [.items[].a | shift(3)]",
        "def add(x;y): x+y; add(.items[0].a; .m.c)",
        'if .enabled then "ok" elif .m.c>0 then "maybe" else "no" end',
        'try .items[0].b.missing catch .', ".name.bad?, .items[]?.a",
        '.missing // false // "fallback"', '(.items[].b, false) // "none"',
        '(.items[] | {(.b):.a})', '{"é": .name, key: (.m | keys)}',
        '"hello \\(.name), total \\(.items | length)"',
        '.items | .[] | "\\(.a):\\(.b)"',
        '.m | keys, keys_unsorted, to_entries, (to_entries|from_entries)',
        '.m | map_values(.+1)', '.m | has("a"), has("z")',
        '.m | "a" as $key | . as $obj | $key | in($obj)',
        '.items |= reverse', '.m.c += 10', '.m.a -= 1', '.m.c *= 2',
        '.m.c /= 7', '.m.z //= true', '.items[1].b = .name',
        '.items[].a |= .+1', '(.m.a,.m.b) |= .+1',
        '.items[1:2] = [{"x":2}]', '.gone.deep = 4',
        'del(.m.a,.name)', 'del(.items[0,2])', 'del(.items[] | select(.a==2))',
        'walk(if type=="number" then .+1 else . end)', '[..|type]',
        '.items | contains([{"b":"m"}])', '.m | inside({a:0,b:1,c:42,d:99})',
        '.name | length, utf8bytelength, explode, (explode | implode)',
        '.name | ascii_upcase, ascii_downcase, startswith("S"), endswith("en")',
        '.name | tojson | fromjson', '.items | tostring | fromjson',
        '.name | @text, @json, @base64, (@base64|@base64d), @uri, (@uri|@urid)',
        '.items[] | [.a,.b,null,true] | @csv, @tsv, @sh',
        '.items | map(.b) | join(" / ")', '.items | map(.a) | reverse | sort | unique',
    ]:
        yield ["-c", query], encoded(document)

    for query, value in [
        ("[.[] | values]", [None, 0, True, False, {}]),
        ("[.[] | type]", [None, False, 1, "foo", [], {}]),
        ("sort, unique, min, max", [True, 4, None, "abc", [], {}, 5, 2, 4, False]),
        ("sort", [{"b": 2, "a": 0}, {"a": 1}, {"b": 1}, {"a": 0, "b": 1}]),
        ("sort_by(.k) | map(.x)", [{"k": i % 3, "x": i} for i in range(80)]),
        ("[range(3)], [range(5;1;-2)]", None),
        ("limit(3; range(100000000))", None),
        ("first(range(100000000)), nth(2; range(100000000))", None),
        ("isempty(empty), isempty(.)", None),
        ("[while(.<4;.+1)], until(.>=2;.+1)", 0),
        ("limit(4;repeat(.))", "again"),
        ("transpose", [[1, 2, 3], [4, 5], []]),
        ("[combinations]", [[1, 2], ["a", "b"]]),
        ("[combinations(2)]", [1, 2]),
        ("[.[]|floor,ceil,round,abs]", [-1.5, 0.3, 2.8]),
        ("[.[] | tonumber]", ["3", "-2.50", "1e4", ".125", "00.200"]),
        # Like bjq, accept surrounding whitespace in numeric strings. jq
        # 1.8.2 instead drops these entries under try tonumber.
        (".[] |= try tonumber", ["1", " 4", "5 ", "2x", "-0.25"]),
        ("[.[] | fromdate | todate]", ["1970-01-01T00:00:00Z", "2024-02-29T12:30:01Z"]),
        ("[.[]|try (1/.) catch .]", [0, 1, 2, 3]),
        ("[.[]|try .a catch .]", [None, True, False, [0], "foo", {"a": 1}]),
        ("[.[] | try error(.) catch .]", ["message", {"case": 1}]),
        ("(.[0]+.[1]),(.[0]*.[1])", [{"x": {"a": 1}}, {"x": {"b": 2}, "y": 3}]),
        ("[.[0] - .[1]]", [[1, 2, 3, 2], [2, 4]]),
        ("[5%2,11/4, -1, 2*3+4, (2+4)*3]", None),
        ('[. + "!", . * 2, . / "x"]', "αxβ"),
        ('[split(","), split(""), indices("a"), index("a"), rindex("a")]', "éa,a,"),
        ('[bsearch(3),bsearch(8)]', [1, 2, 3, 4, 5]),
        ('map(try bsearch(0) catch .)', [None, False, 3, "aa", {"a": 2}, [], [0]]),
        ('[trim,ltrim,rtrim,ltrimstr("  "),rtrimstr(" ")]', "  abc  "),
        ('@html, @uri, @base64', '<&"é\n>'),
        ('@uri "https://example.com/?q=\\(.)"', "a b/☃"),
        ('[test("a";"i"),test("z")]', "A"),
        ('match("(?<head>a)(b)?";"g")', "éaab"),
        ('capture("(?<left>[a-z]+)=(?<right>[0-9]+)")', "key=42"),
        ('scan("([a-z])([0-9])")', "a1 b2"),
        ('sub("(?<x>a)";"X\\(.x)"), gsub("a";"-")', "aab"),
        ('splits(",")', "a,b,,"),
        ('gsub("";"-")', "xyz"),
        ('from_entries', [{"key": "a", "value": False}, {"Name": "b", "Value": 42}]),
        ('from_entries', [{"key": f"k{i % 3999}", "value": i} for i in range(5000)]),
    ]:
        yield ["-c", query], encoded(value)


def generators():
    """Repeated outputs, variable binding, optional paths and regex captures."""
    for query, value in [
        ('try (1,error("caught")) catch .', None),
        ('[nth(("a","b","missing"))]', {"a": 1, "b": None}),
        ('[try nth(-0.25;0,1) catch ., try limit(-0.75;0,1) catch .]', None),
        ('first(try range(10000)), limit(3; try range(2000))', None),
        ('[if (true,false) then "first" else "second" end]', None),
        ('def down: if .>0 then ., (.-1|down) else . end; [down]', 10),
        ('def f($x): def g($y): [$x,$y]; g(4); f(3)', None),
        ('[.[] as $x | .[] as $y | [$x,$y]]', [1, 2, 3]),
        ('[foreach .[] as $x (0; . + $x)]', [1, 2, 3]),
        ('[.a = (1,2)], [.a += (1,2)], [.a |= (1,2)]', {"a": 5}),
        ('.a.b |= empty', None),
        ('.a.b |= (select(. != null))', {"a": None}),
        ('del(.missing.deep)', None),
        ('del(.[-8]), (.[-8] |= empty)', ["x", "y"]),
        ('[.a = empty], [.x.y += empty]', False),
        ('(.a,.a,.b) |= . + 1', {"a": 1, "b": 2}),
        ('.[.key] += .increment', {"key": "n", "n": 7, "increment": 2}),
        ('(.[1:] |= reverse), (.[1:2] = ["a","b"])', [1, 2, 3]),
        ('[.[:1.2], .[1.9:3.1], .[-2.5:-0.1]]', "aé中😀z"),
        ('map(try .[1:2] catch .)', [None, False, 3, "aé中", {}, [1, 2]]),
        ('map(try (.[1:2] = [7]) catch .)', [None, False, 3, "aé中", {}, [1, 2]]),
        ('map(try (.[1:2] |= .) catch .)', [None, True, 3, "abc", {}, [1, 2]]),
        ('map(try del(.[1:2]) catch .)', [None, True, 3, "abc", {}, [1, 2]]),
        ('map(try (.[1:2] = "xyz") catch .)', [None, "abc", [1, 2]]),
        ('map(try (.a[1:2]? = [7]) catch .)', [{"a": "abc"}, {"a": 1}, {"a": [1, 2]}]),
        ('map(try (.["bad":2] = [1]) catch .)', [None, 3, "abc", {}, [1, 2]]),
        ('map(try (.[:true]) catch .)', [None, 3, "abc", {}, [1, 2]]),
        ('[indices("aa"), index("aa"), rindex("aa")]', "aaaaa"),
        ('[indices([1,1]), index([1]), rindex([1,1])]', [1, 1, 1, 1]),
        ('[test(("a","A");("","i"))]', "aaabb"),
        ('[match(("a","b");"g") | .string | test("a")]', "ababa"),
        ('[match("(?<x>é)(b)?";"g")]', "aébéé"),
        # The n flag suppresses empty matches in both implementations.
        # Check the same inputs without n against jq results below.
        ('[match("a*";"gn")]', "baab"),
        ('[scan("(a)?(x)")]', "x ax"),
        ('[gsub("a";("x","y"))]', "aaab"),
        ('[gsub("a";empty), gsub("a";null)]', "abba"),
        ('[gsub("(?<x>a|b)"; if .x=="a" then ("A","M") else "B" end)]', "a-b-a"),
        ('[sub("a";("one","two"))]', "abba"),
        ('[splits("a*";"n")]', "aabba"),
        ('[first(match("a|b";"g"))]', "abba"),
    ]:
        yield ["-c", query], encoded(value)


    record = {"a": 1, "b": 2, "names": ["first", "second"], "vals": [11, 12, 13, 14]}
    for query in [
        'def f(x;$a;y;$b): [x,$a,y,$b]; [f(.a;(.a,.b);.b;(1,2))]',
        'def f($x;$y): [$x,$y]; [f(empty;2)]',
        '{id:.a, sub:{x:.a,y:.b}, nested:{x:.vals[], y:.names[]}}',
        '{(.names[]): .vals[], out:{x:.a}}',
        '{(("one","two")): (1,2), key:"foo"}',
        '[.vals[(0,2):(1,3)]], [.vals[.a:.b]], [.vals[empty:]]',
        '[.vals[:(1,2)] = [9]], [.vals[(1,2):(2,3)] |= reverse]',
        '[range((2,3);(4,3);(2,1))]',
        '[limit((2,1);.vals[])], [nth((2,1);.vals[])]',
        '[.names | combinations((1,2))], [.names | combinations(empty)]',
        '[reduce .vals[] as $x ((0,1); .+$x)]',
        '[foreach .vals[] as $x (0; (.,.+$x))]',
        '[0 | while(.<3;(.+1,.+2))], [0 | until(.>=3;(.+1,.+2))]',
        '.missing' * 1000,
        '|'.join(['.'] * 500 + ['(.a,.b)'] + ['.'] * 500),
        ' and '.join(['.a'] * 400 + ['(true,false)'] + ['.b'] * 400),
    ]:
        yield ["-c", query], encoded(record)


def generator_semantics():
    """Use jq 1.8.2 results where bjq 0.1.1 differs or lacks a filter."""
    for query, value, expected in [
        # Empty streams have no last item. An actual null still counts.
        ('[first(empty),last(empty),nth(5;empty)]', None, []),
        ('[last(.[]),last(null),last(false),last(1,2),last]', [], [None, False, 2, None]),
        ('[last(try error(1)),try last(1,error("boom")) catch .]', None, ["boom"]),
        ('[limit(0.25;.[]),limit(1.2;.[]),skip(1.2;.[]),nth(1.2;.[])]',
         [10, 11, 12], [10, 10, 11, 11, 12, 11]),
        ('[try skip(-0.5;.[]) catch "invalid"]', [1, 2], ["invalid"]),
        ('[nth([1,2,1]), .[[1,2,1]], nth({start:1,end:-1})]',
         [1, 2, 1, 2, 1], [[0, 2], [0, 2], [2, 1, 2]]),
        ('nth({start:1,end:-1})', "🐝hi!", "hi"),
        ('map(abs)', ["abc", [], {"a": 1}, -2], ["abc", [], {"a": 1}, 2]),
        # A catch intercepts its own producer's error, preserving earlier
        # results. An error in a downstream pipe reaches the outer catch.
        ('[try ((1,error("inside")) | try . catch "wrong") catch .]', None, [1, "inside"]),
        ('[try ((try . catch "wrong") | error({outside:1})) catch .]', None, [{"outside": 1}]),
        # A zero-width match can follow a nonempty hit, including at EOF.
        ('[match("a*";"g")]', "baab", [
            {"offset": pos, "length": len(text), "string": text, "captures": []}
            for pos, text in [(0, ""), (1, "aa"), (3, ""), (4, "")]]),
        ('[splits("a*")]', "aabba", ["", "", "b", "b", "", ""]),
        ('[scan("a*")]', "baab", ["", "aa", "", ""]),
        ('gsub("[^a-z]*(?<x>[a-z]*)";"Z\\(.x)")', "123foo456bar", "ZfooZbarZ"),
        ('[gsub("a*";"-"), gsub("a*";"-";"n"), sub("a*";"-")]', "aa", ["--", "-", "-"]),
        # Retain UTF-8 scalar boundaries. Advancing one byte after an
        # empty hit can give duplicate offsets in jq 1.8.2.
        ('[match("a*";"g")|[.offset,.length]]', "aéa", [[0, 1], [1, 0], [2, 1], [3, 0]]),
    ]:
        yield ["-c", query], encoded(value), 0, lines([expected])


def known():
    """Check cancellation and depth guards independently of the reference."""
    record = encoded({"a": 1, "b": 2, "vals": [11, 12, 13, 14]})
    for query, result in [
        ('def f(x;$n;y;$m): [x,$n,y,$m]; first(f(.a;range(1000000);.b;(1,2)))', [1, 0, 2, 1]),
        ('first({x:range(1000000),y:range(10)})', {"x": 0, "y": 0}),
        ('first({(("first","second")):range(1000000)})', {"first": 0}),
        ('first(.vals[range(1000000)])', 11),
        ('first(range(range(1000000)))', 0),
        ('first(range(1;range(1000000)))', 1),
        ('first(range(1;4;range(1000000)))', 1),
        ('first(limit(range(1000000);7))', 7),
        ('first(nth(range(1000000);7))', 7),
        ('first(reduce range(3) as $i (range(1000000);.+$i))', 3),
        ('first(foreach range(1) as $i (0;range(1000000)))', 0),
        ('first([1,2,3] | combinations(range(1000000)))', []),
    ]:
        yield ["-c", query], record, 0, encoded(result) + b"\n"
    yield ["-nc", "def forever: forever; forever"], b"", 5, b""
    yield ["-nc", "reduce range(2048) as $x (null; [.])"], b"", 5, b""


def unordered():
    """Vary every key order. Similar prefixes exercise member-table collisions."""
    generator = random.Random(27)
    for width in (12, 64, 65):
        rows = []
        for i in range(175):
            pairs = [
                ("a", i + 3), ("user", {"id": i, "name": f"Zoë {i}", "tags": [i, True]}),
                ("path", f"/api/{i}"), ("status", 100 + i * 7 % 500),
                ("skip", False), ("extra", None),
            ]
            pairs.extend((f"key{k}", i + k) for k in range(width - len(pairs)))
            generator.shuffle(pairs)
            row = encoded(dict(pairs))
            if i % 31 == 15:
                row = row[:-1] + b',"user":{"id":0,"name":"last"}}'
            elif i % 11 == 4:
                row = row.replace("ë".encode(), b"\\u00eb")
            elif i % 13 == 6:
                row = row.replace(b'"/api/', b'"\\/api/')
            rows.append(row)
        stream = b"\n".join(rows)
        for args in [
            ["-c", "."], ["-Sc", "."], ["-r", ".user.name"],
            ["-c", "select(.status>=400) | {id:.user.id, name:.user.name, path, a}"],
            ["-Sc", "[.user, .key1, .a, .path]"],
            ["-c", ".user.id += 7"], ["-s", "length"],
            ["-s", "map(select(.a>10)) | length"],
        ]:
            yield args, stream


def boundaries():
    """Partial reads, Unicode validity and numeric spelling across execution paths."""
    item = encoded({"text": "}[, quote \" and slash \\ 🐝", "v": [1, 2, 3]})
    large = b"[\n" + b",\n".join([item] * 12000) + b"]"
    mixed = item + b"\n" + large + b"\n" + item
    for args in [["-c", "length"], ["-s", ".[1] | length"], ["-sc", "map(length)"]]:
        yield args, mixed
    yield ["-c", "length"], mixed + b"\n" + large[:-1], 5
    yield ["-sc", "reverse"], mixed + b"\n[", 5
    yield ["-c", "."], b"[" * 128 + b"null" + b"]" * 128
    yield ["-c", "."], b"[" * 129 + b"null" + b"]" * 129, 5
    yield ["-c", "(" * 64 + "." + ")" * 64], b"1"
    yield ["-c", "(" * 65 + "." + ")" * 65], b"1", 3
    yield ["-Rc", "."], b"\xe1\x80\n\xfe\xff\n\xf0\x95\x95\n\xf1\x91Z\n\xed\xbf\xbf\n"
    yield ["-c", "[., abs, length, -., floor, ceil, round]"], (
        b"0.0 -0.0 -1.00 1.00 -1e-400 -1.2e-310 -1.000e8 9007199254740993"
    )
    yield ["-c", "[. == 1, . == (1+0), . == ([0] | length), . == (4%3)]"], (
        b"1.0000000000000001 1.00 2 1"
    )
    yield ["-c", "[sort,unique,group_by(.)]"], (
        b"[1.00000000000000001,1,1.0,1.000000000000000005,0.99999999999999999]"
    )
    for bad in (b'"\\udc00"', b'"\\ud800a"', b'"\\ud800\\u0041"', b'"\xf4\x90\x80\x80"'):
        rows = b'{"x":"\\ud83d\\ude00","value":0.001e2}\n' * 4
        yield ["-s", "length"], rows + b'{"x":' + bad + b',"value":9}\n' + rows, 5


def streams():
    rows = b"\n".join(logs(10001))
    for args in [
        ["-r", ".user.name"], ["-Sr", ".user.name"], ["-c", "."], ["-Sc", "."],
        ["-c", "select(.status >= 400) | {id:.user.id,path,ms}"],
        ["-Sc", "select(.status >= 400) | {ms, path, id:.user.id}"],
        ["-c", "select(.status >= 201 and .status < 400) | .user.name"],
        ["-c", "{id, user: {uid: .user.id, nick:.user.name}, tags:.tags[0]}"],
        ["-c", '.ms |= .+1'], ["-c", '.ms += 3'], ["-c", '.user.name = "guest"'],
        ["-s", "length"], ["-s", "map(select(.status >= 400)) | length"],
        ["-s", ".[0].id"], ["-s", ".[8765].user.name"], ["-s", ".[-4].path"],
        ["-s", "reverse | .[0].id"], ["-s", "reverse | .[-2].status"],
        ["-sc", "group_by(.status) | map({status:.[0].status,n:length})"],
        ["-sc", "reverse"], ["-sc", "group_by(.status)"],
        ["-sc", "."], ["-sc", "reverse | reverse"], ["-sc", "reverse | .[-1]"],
        ["-c", "[.user, .path, .tags]"], ["-S", ".user"],
        ["-c", "--argjson", "item", '{"x":[1,2]}', "{arg:$item, u:.user.name}"],
    ]:
        yield args, rows

    special = b'{"x":"\\u00e9","v":1.5e2}\n{"x":"text","v":30}\n'
    special += b'{"x":"\\ud83d\\ude00","v":0.0000001}\n{"x":"\\\"","v":-0}\n'
    special += b'{"x":"x","v":1,"x":"y"} {"x":null,"v":true}\n'
    for query in [".", ".x", ".v", "select(.v>=1)|{x,v}", ".v = null"]:
        yield ["-c", query], special

    yield from [
        (["-c", "."], b'\xef\xbb\xbf{"z":"\\u007f\\u0000\\t","a":[1,null,true,{}]}'),
        (["-c", "."], b"-0 0.0 1.00 2.500e2 1e-6 1e-8 100e4 1e309 1234567890123456789012345"),
        (["-c", ". + 0"], b"0.1 1e-05 1e-06 1.23e17 1e300 3e-323"),
        (["-S", "."], b'{"y": [1,{},[]], "x": {"y": false, "x": true}}'),
        (["--raw-output0", ".x"], b'{"x":"yes"} {"x":false}'),
        (["--raw-output0", "."], b'"a\\u0000b"', 5),
        (["-rj", ".[]"], b'["hi","!",42]'),
        (["-Rc", "."], b"hello\r\nworld\n\nunterminated"),
        (["-Rsc", "."], b"hello\nworld\n"),
        (["-Rc", "."], b"\xffbad\n"),
        (["-nce", "{x:1}"], b"invalid"),
        (["-e", "empty"], b"null", 4),
        (["-e", "."], b"true false", 1),
        (["-e", "."], b"", 4),
        (["-c", "empty"], b"null"),
        (["-c", "1/0"], b"1", 5),
        (["-c", "map("], b"[]", 3),
        (["-c", "not_a_function"], b"null", 3),
        (["-nc", "--arg", "s", "word", "--argjson", "n", "7", "[$s,$n,$ARGS]"], b""),
        (["-nc", "--args", "$ARGS", "one", "two"], b""),
        (["-nc", "--jsonargs", "$ARGS", "1", "true", "[3]"], b""),
        (["-nc", "--", "-1"], b""),
        (["-n", "--argjson", "x", "bad", "$x"], b"", 2),
        (["-c", ".x"], b'{"x":2}\n1\n{"x":4}'),
    ]

    good = b'{"x":10,"s":"ok"}\n'
    for bad in [
        b"01", b"1.", b"1e+", b"falsee", b'"\\ud800"', b'"\\udc00"',
        b'"\xff"', b'{"x":1,}', b'{"x":', b'{"x":01,"s":"ok"}',
        b'{"x":10,"s":"\xc0\x80"}', b'{"x":10,"s":"\\q"}', b'{"x":1,"s":false]',
    ]:
        yield ["-c", "."], good * 3 + bad + b"\n" + good * 3, 5


def cases(folder):
    yield from filters()
    yield from generators()
    yield from streams()
    yield from unordered()
    yield from boundaries()
    yield from variations()
    first = folder / "one.json"
    second = folder / "two.json"
    program = folder / "pick.jq"
    first.write_bytes(b'\xef\xbb\xbf{"v":1}\n{"v":2}')
    second.write_bytes(b'{"v":3}\n')
    program.write_text("# query file\n.v\n", encoding="utf-8")
    yield ["-c", "-f", str(program), str(first), str(second)], b""
    yield ["-sc", "map(.v)", str(first), str(second)], b""
    yield ["-sc", "reverse", str(first), str(second)], b""
    yield ["-sc", ".[-2].v", str(first), str(second)], b""
    yield ["-nc", "--slurpfile", "xs", str(first), "$xs"], b""
    yield ["-nc", "--rawfile", "raw", str(second), "$raw"], b""


def lines(values):
    return b"".join(encoded(v) + b"\n" for v in values)


def variations():
    """Generate ordinary queries and records without sharing the interpreter's plan."""
    rng = random.Random(72)
    keys = ["a", "b", "space key", "β", 'quoted"', "🧮", "path/to/x"]
    records = []
    for i in range(700):
        rng.shuffle(keys)
        box = {key: rng.randrange(-100, 101) for key in keys}
        record = {"n": i, "box": box, "tag": rng.choice(keys), "values": list(box.values())}
        records.append(dict(reversed(list(record.items()))) if i % 5 == 0 else record)
    raw = lines(records)
    for index in range(24):
        name = json.dumps(rng.choice(keys), ensure_ascii=False)
        field = f".box[{name}]"
        k = rng.randint(1, 9)
        expression = f"({field} * {k} + .n)"
        query = [
            f"select({expression} >= {rng.randrange(600)}) | {{tag,n,score:{expression}}}",
            f"{field} |= (. - {k})",
            f".values | map(select(. >= {k}) | . * {k}) | sort",
            f"{{n, chosen:{field}, other:.box[.tag], key:.values[{k}]}}",
        ][index % 4]
        yield ["-c", query], raw
    yield ["-sc", "group_by(.tag) | map({name:.[0].tag,n:length,sum:(map(.n)|add)})"], raw
    yield ["-sc", "sort_by(.box.a,.box.b) | map(.n)"], raw
    yield ["-c", "try @urid catch ."], lines(["%ff", "%C0%81", "%F0%93%81", "☀%20%C3%A9"])
    yield ["-c", "try @base64d catch ."], lines(["/w==", "4piD", "eA", "bad!"])


def random_tree(rng, depth):
    if depth <= 0 or not rng.randrange(4):
        return rng.choice([None, True, False, rng.randrange(-40, 50), 'a"b', "", "😺", "\0"])
    if rng.randrange(2):
        return [random_tree(rng, depth - 1) for _ in range(rng.randrange(6))]
    keys = ["a", "b", "", "a/b", "☃", "Δ", "🐝", "\t\n", '"', "\\"]
    return {key: random_tree(rng, depth - 1) for key in rng.sample(keys, rng.randrange(6))}


def walk(value, path=()):
    yield path, value
    if isinstance(value, (list, dict)):
        for key, child in enumerate(value) if isinstance(value, list) else value.items():
            yield from walk(child, (*path, key))


def events(value, path=()):
    if not isinstance(value, (list, dict)) or not value:
        yield [path, value]
    else:
        for key, child in enumerate(value) if isinstance(value, list) else value.items():
            yield from events(child, (*path, key))
        yield [(*path, key)]


def delete_paths(value, paths, prefix=()):
    if prefix in paths:
        return None
    if isinstance(value, list):
        return [
            delete_paths(child, paths, (*prefix, i))
            for i, child in enumerate(value) if (*prefix, i) not in paths
        ]
    if isinstance(value, dict):
        return {
            key: delete_paths(child, paths, (*prefix, key))
            for key, child in value.items() if (*prefix, key) not in paths
        }
    return value


def structural_cases():
    """Check path, update and streaming semantics against independent Python traversals."""
    rng = random.Random(354)
    trees = [random_tree(rng, 5) for _ in range(180)]
    trees.append({"long": ["A" * 65535 + "\n🐝", "\\", '"', {"é": 3}]})
    raw = b"\xef\xbb\xbf" + b"\n ".join(
        json.dumps(v, indent=2).encode() if i % 5 == 0 else encoded(v)
        for i, v in enumerate(trees)
    )
    stream = [e for tree in trees for e in events(tree)]
    records = lines(trees)
    event_bytes = lines(stream)
    for argv, expected in [
        (["--stream", "-c", "."], event_bytes),
        (["--stream", "-cs", "."], lines([stream])),
        (["--stream", "-nc", "inputs"], event_bytes),
        (["--stream", "-nc", "fromstream(inputs)"], records),
        (["-c", "tostream"], event_bytes),
        (["-c", "fromstream(tostream)"], records),
        (["-nc", "inputs"], records),
        (["-c", ".,inputs"], records),
        (["-nc", "[inputs]"], lines([trees])),
    ]:
        yield argv, raw, 0, expected
    yield ["-nc", "fromstream(inputs)"], event_bytes, 0, records

    examples, projected, removed, updated = [], [], [], []
    for tree in trees:
        paths = list(walk(tree))
        selected = rng.choice(paths)[0]
        drops = sorted((rng.choice(paths)[0] for _ in range(rng.randrange(8))), key=len)
        new = random_tree(rng, 2)
        examples.append({"x": tree, "p": selected, "y": new, "d": drops})
        projected.append([[path, value] for path, value in paths if path])
        removed.append(delete_paths(tree, set(drops)))
        if selected:
            result = copy.deepcopy(tree)
            at = result
            for key in selected[:-1]:
                at = at[key]
            at[selected[-1]] = new
            updated.append(result)
        else:
            updated.append(new)
    data = lines(examples)
    for query, expected in [
        (".x | [paths as $p | [$p,getpath($p)]]", projected),
        (". as {$x,$p,$y} | $x | setpath($p;$y)", updated),
        (". as {$x,$p,$y} | $x | getpath($p) = $y", updated),
        (". as {$x,$d} | $x | delpaths($d)", removed),
        (". as {$x,$d} | $x | del(getpath($d[]))", removed),
    ]:
        yield ["-c", query], data, 0, lines(expected)


def extended_cases():
    """Check CLI, date, generator and syntax behavior beyond bjq's options."""
    for query, result in [
        ("[label $out | range(100000) | if . == 3 then break $out else . end]", [0, 1, 2]),
        ("[skip(2;range(5))]", [2, 3, 4]),
        ('"aé中" | [path(.[1:2]), getpath(path(.[1:2]))]', [[{"start": 1, "end": 2}], "é"]),
        ("[{a:1},{a:2}] | reduce .[] as {$a} (0; .+$a)", 3),
        ("[{a:[1,2]},{a:{key:4}}] | [.[] as {a:[$x,$y]} ?// {a:{key:$x}} | [$x,$y]]",
         [[1, 2], [4, None]]),
        ('[{k:"a",x:4},{k:"b",x:9}] | [JOIN(INDEX(.k);.[];.k;.[1].x)]', [4, 9]),
        ('"a" | IN("b","a")', True),
        ('0 | [sqrt, sin, atan2(0;2), pow(2;3), hypot(3;4)]', [0, 0, 0, 8, 5]),
        ('"bé.a.B" | split("\\\\.";"i")', ["bé", "a", "B"]),
        ("[1,\n# hidden \\\n2,\n3]", [1, 3]),
        ("[1,\r\n# visible \\\\\r\n2,\r\n3]", [1, 2, 3]),
        ('"2024-02-29T03:00:00+0300"|strptime("%FT%T%z")|strftime("%F %a %j %R")',
         "2024-02-29 Thu 060 00:00"),
        ('"2020-W53-5"|strptime("%G-W%V-%u")|strftime("%F")', "2021-01-01"),
        ('"2021-02-29" | try strptime("%F") catch "invalid"', "invalid"),
        ('-0.75 | gmtime', [1969, 11, 31, 23, 59, 59.25, 3, 364]),
        ('-0.75 | gmtime | mktime', -0.75),
        ("now | type", "number"),
        ("[input_filename,input_line_number]", [None, 0]),
        ("[$ENV.PAGER,env.LC_ALL,$ENV.MISSING]", ["less", "C", None]),
        ('builtins | (index("length/0") != null and index("strptime/1") != null)', True),
    ]:
        yield ["-nc", query], b"", 0, lines([result])

    for zone in ("America/New_York", "EST5EDT,M3.2.0,M11.1.0"):
        times = [1710053999, 1710054000, 1730613599, 1730613600]
        expected = ["01:59:59 -0500 EST", "03:00:00 -0400 EDT",
                    "01:59:59 -0400 EDT", "01:00:00 -0500 EST"]
        yield ["-c", 'strflocaltime("%T %z %Z")'], lines(times), 0, lines(expected), False, zone
    yield ["-c", "localtime"], b"0", 0, lines([[1970, 0, 1, 9, 0, 0, 4, 0]]), False, "Asia/Tokyo"
    yield ["-c", "localtime"], b"0", 5, b"", True, "Bad/zone"
    yield ["-nc", "[inputs|[.,input_filename,input_line_number]]"], b"1\n[2,\n3]\n", 0, (
        b'[[1,"<stdin>",1],[[2,3],"<stdin>",3]]\n'
    )
    yield ["-nc", "[input,input,try input catch .]"], b"1 2", 0, b'[1,2,"break"]\n'
    yield ["-nc", "[limit(1;inputs)]"], b'{"x":1} {"y":', 0, b'[{"x":1}]\n'
    yield ["-nc", "[inputs]"], b'{"x":1} {"y":', 5, b""
    yield ["-nc", "1,halt,2"], b"", 0, b"1\n"
    yield ["-nc", '"message"|halt_error(23)'], b"", 23, b"", b"message"
    yield ["-nc", '[debug("trace"),stderr]'], b"", 0, b"[null,null]\n", b'["DEBUG:","trace"]\nnull'
    yield ["--raw-output0", '"a","\\u0000","tail"'], b"1\n2\n", 5, b"a\0a\0"
    yield ["--stream-errors", "-c", "."], b"[1,]\ntrue\n", 0, (
        b'[[0],1]\n["Invalid JSON value at line 1, column 3",[1]]\n[[],true]\n'
    )
    yield ["--seq", "-c", "."], b"1\x1e1\n\x1e2\n", 0, b"\x1e1\n\x1e2\n"
    yield ["--seq", "-cs", "."], b"1\x1e2 3\n[0,1\x1e[4,5]\n", 0, b"\x1e[2,3,[4,5]]\n", True
    yield ["--tab", "-a", "."], lines([{"z": ["🐝", 5]}]), 0, (
        b'{\n\t"z": [\n\t\t"\\ud83d\\udc1d",\n\t\t5\n\t]\n}\n'
    )
    yield ["--indent", "8", "."], b"null", 2, b""
    yield ["--indent", "0", "."], b'{"z":[3]}', 0, b'{\n"z": [\n3\n]\n}\n'
    yield ["-C", "-c", "."], b'{"x":1}', 0, (
        b'\x1b[1;39m{\x1b[1;34m"x"\x1b[1;39m:\x1b[0;39m1\x1b[0m\x1b[1;39m}\x1b[0m\n'
    )
    for invalid in [b'"\\udc00"', b'"\\ud800"', b'"\xf4\x90\x80\x80"', b"1e+", b"truee"]:
        yield ["--stream", "-c", "."], b"[" + invalid + b"]", 5, b""
        yield ["-nc", "[inputs]"], b"[" + invalid + b"]", 5, b""


def module_cases(folder):
    root = folder / "libs"
    nested = root / "kit"
    nested.mkdir(parents=True)
    (root / "data.json").write_text("1\n2\n3\n")
    (root / "math.jq").write_text("def scale($n): . * $n;\n")
    (nested / "kit.jq").write_text(
        'module {version:1.2, tags:["one","two"]};\n'
        'import "data" as $items;\n'
        'import "math" as m {search:["./.."]};\n'
        'def total: ($items::items | add) | m::scale(2);\n'
        'def total($n): total + $n;\n'
    )
    (root / "override.jq").write_text("def total: 42;\n")
    (root / "loop.jq").write_text('include "loop";\n')
    (root / "invalid.json").write_text('{"no":')
    (root / "invalid.jq").write_bytes(b'\xff')
    (folder / "outside.jq").write_text("def outside: 1;\n")
    for query, value in [
        ('include "kit"; [total,total(5)]', [12, 17]),
        ('import "kit" as k; import "kit" as a; [k::total,a::total(1)]', [12, 13]),
        ('include "kit"; include "override"; [total,total(5)]', [42, 17]),
        ('import "data" as $d; [$d,$d::d]', [[1, 2, 3], [1, 2, 3]]),
        ('"kit"|modulemeta|[.version,.tags,.defs,(.deps|length)]',
         [1.2, ["one", "two"], ["total/0", "total/1"], 2]),
        ('"kit"|modulemeta|.deps[1]', {"search": ["./.."], "as": "m", "is_data": False, "relpath": "math"}),
    ]:
        yield ["-nc", "-L" + str(root), query], b"", 0, lines([value])
    for invalid in [
        'include "loop"; .', 'include "invalid"; .', 'import "invalid" as $d; .',
        'include "missing"; .', 'include "kit"; m::scale(2)', 'include "kit"; $items',
        'include "../outside"; outside', 'include "outside" {search:"../"}; outside',
        'include "kit/kit"; total', 'include "kit" {search:"/"}; total',
        'include "kit" {search: [.bad]}; .', 'include "kit" []; .', 'module (. + 1); .',
        'include "kit\\u0000"; .', 'include "kit";',
    ]:
        yield ["-nc", "-L", str(root), invalid], b"", 3, b""
    yield ["-nc", 'include "kit"; .'], b"", 3, b""
    first = folder / "one.json"
    second = folder / "two.json"
    yield ["-nc", "[inputs|[input_filename,input_line_number]]", str(first), str(second)], b"", 0, lines([
        [[str(first), 1], [str(first), 2], [str(second), 1]]
    ])


def pipe_cases():
    yield ["-c", ".id"], [(b'{"id":5}', b"5\n"), (b'{"id":"abc"}', b'"abc"\n')]
    yield ["-c", "--stream", "."], [
        (b'{"a":[1,', b'[["a",0],1]\n'),
        (b'2]', b'[["a",1],2]\n[["a",1]]\n'),
        (b'}', b'[["a"]]\n'),
    ]
    yield ["-nrc", "inputs"], [(b'"\xf0\x9f', b""), (b'\x90\x9d"', "🐝\n".encode())]
    yield ["-Rc", "."], [(b"first\n", b'"first"\n'), (b"second\n", b'"second"\n')]


def environment(zone="UTC"):
    return {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "PAGER": "less", "TZ": zone}


def live(binary, argv, chunks):
    """Read expected results before closing stdin, exercising producer backpressure."""
    with subprocess.Popen(
        [binary, "--unbuffered", *argv], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, bufsize=0, env=environment()
    ) as child:
        try:
            for data, expected in chunks:
                child.stdin.write(data)
                actual = bytearray()
                while len(actual) < len(expected):
                    ready = select.select([child.stdout], [], [], 5)[0]
                    if not ready:
                        return False
                    piece = child.stdout.read(len(expected) - len(actual))
                    if not piece:
                        return False
                    actual.extend(piece)
                if actual != expected:
                    return False
            remaining, errors = child.communicate(timeout=5)
            return child.returncode == 0 and not remaining and not errors
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def run(tool, argv, data, zone="UTC"):
    return subprocess.run(
        [tool, *argv], input=data, capture_output=True, timeout=15, env=environment(zone)
    )


def independent(folder):
    yield from generator_semantics()
    yield from known()
    yield from structural_cases()
    yield from extended_cases()
    yield from module_cases(folder)


def describe(label, result):
    digest = hashlib.sha256(result.stdout).hexdigest()[:12]
    print(f"  {label} exit {result.returncode}, sha {digest}, "
          f"{result.stdout[:180]!r}, {result.stderr[:120]!r}")


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--bin", type=Path, required=True)
    args.add_argument("--reference", type=Path, required=True)
    options = args.parse_args()
    binary = options.bin.resolve()
    reference = options.reference.resolve()
    bad = total = 0
    with tempfile.TemporaryDirectory(prefix="cjq-", dir=binary.parent) as work:
        for argv, data, *expected in cases(Path(work)):
            total += 1
            status = expected[0] if expected else 0
            oracle = run(reference, argv, data)
            actual = run(binary, argv, data)
            if (
                actual.returncode != status
                or oracle.returncode != status
                or actual.stdout != oracle.stdout
                or bool(actual.stderr) != bool(oracle.stderr)
            ):
                bad += 1
                print(f"FAIL {total} {argv!r} expected status {status}, input {data[:100]!r}")
                describe("bjq", oracle)
                describe("cjq", actual)
        for argv, data, status, output, *settings in independent(Path(work)):
            total += 1
            stderr = settings[0] if settings else status != 0
            zone = settings[1] if len(settings) > 1 else "UTC"
            result = run(binary, argv, data, zone)
            actual_error = bool(result.stderr) if isinstance(stderr, bool) else result.stderr
            if (result.returncode, result.stdout, actual_error) != (status, output, stderr):
                bad += 1
                print(f"FAIL {total} {argv!r} expected status {status}, output {output[:180]!r}")
                describe("cjq", result)
        for argv, chunks in pipe_cases():
            total += 1
            if not live(binary, argv, chunks):
                bad += 1
                print(f"FAIL {total} --unbuffered {argv!r} did not flush expected results")
    print(f"cjq passed {total - bad}/{total} cases")
    raise SystemExit(bool(bad))


if __name__ == "__main__":
    main()
