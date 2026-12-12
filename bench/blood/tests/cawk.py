#!/usr/bin/env python3
"""Black-box differential tests. All operands are generated in a private directory."""

import argparse
import hashlib
import os
from pathlib import Path
import random
import re
import select
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import awkdata
import awkexpressions
import awktables


# Source text and both test files are pinned together. Loading everything
# before executing a script also keeps the reviewed bytes immutable.
ONE_TRUE_AWK = "72e9b56caddb4a6f8d1405315a5183c26b8650a4"
ONE_TRUE_AWK_DIGEST = "13ab7778aa8a51961b25f91ed9748ebb46e189d6b6adfa716ddcce2b697e89fa"
PROGRAM_PREFIXES = ("p.", "t.", "tt.")


def one_true_awk(path, *, tables=False):
    root = path / "testdir" if (path / "testdir").is_dir() else path
    if tables:
        corpus = {name: (root / name).read_bytes() for name in awktables.COUNTS}
        digest = awktables.DIGEST
    else:
        corpus = {p.name: p.read_bytes() for p in root.iterdir()
                  if p.name.startswith(PROGRAM_PREFIXES) or p.name in ("test.data", "test.countries")}
        digest = ONE_TRUE_AWK_DIGEST
    h = hashlib.sha256()
    for name, data in sorted(corpus.items()):
        h.update(name.encode() + b"\0" + len(data).to_bytes(8, "big") + data)
    if h.hexdigest() != digest:
        raise ValueError(f"wrong One True AWK corpus, expected {ONE_TRUE_AWK}, got SHA-256 {h.hexdigest()}")
    return corpus


def normalize_upstream(name, output):
    def ordered(data):
        return b"".join(sorted(data.splitlines(keepends=True)))

    if name in {"p.43", "t.in2"}:
        return ordered(output)
    if name == "t.intest2":
        # Sort only the array entries between the delimiters of one record.
        return re.sub(rb"(?ms)^<<<\n(.*?)^>>>\n",
                      lambda m: b"<<<\n" + ordered(m.group(1)) + b">>>\n", output)
    return output


def generated(seed):
    """One reproducible program and synthetic input, with no external I/O."""
    rng = random.Random(seed)
    choice = rng.choice
    rand = rng.randrange
    sep = choice([" ", " ", " ", ",", "\t", ":", "|"])
    atoms = [
        "alpha", "beta", "gamma", "X1", "yZ", "égo", "ß", "β", "中", "NULL", " ", "\t",
        "foo", "bar", "aabb", "001", "0", "1", "+01", "-01", "1.75", "-.15", ".75", "-1.4e-5",
        "4e4", "42k", "3.", "1e", "x+y", "0.000013", "0x10", "2e-3", "1.2e+5", "00000000000000001", "",
    ]

    def atom():
        return choice(atoms + [str(rand(123456)), f"{rand(1,250)}.{rand(999):03d}",
                               choice("abcdef") * rand(1, 26)])

    def row():
        fields = [atom() for _ in range(rand(0, 20))]
        delim = sep if sep != " " else choice([" ", "  ", "\t", " \t "])
        prefix = choice(["", " ", "\t"]) if sep == " " else ""
        return prefix + delim.join(fields) + choice(["", "", "", " "])

    data = "\n".join(row() for _ in range(rand(1, 25))) + choice(["", "\n", "\n"])

    def number():
        return choice(["0", "1", "2", "3", ".2", "-2", "2.45", "7e-7", "3e6", "-2e-4", str(rand(-1000, 1000))])

    def field():
        return "$" + str(rand(0, 24))

    def value():
        return choice([number(), field(), '"' + atom() + '"', "NR", "NF", "a", "b"])

    def expression(depth=0):
        if depth >= 3 or rand(4) == 0:
            return value()
        op = rand(6)
        if op == 0:
            return f'({expression(depth+1)} {choice(["+", "-", "*"])} {expression(depth+1)})'
        if op == 1:
            return f'({expression(depth+1)} {choice(["%", "/"])} {rand(1, 999)})'
        if op == 2:
            return f'({expression(depth+1)} {choice(["==", "!=", "<", "<=", ">", ">="])} {expression(depth+1)})'
        if op == 3:
            return f"({expression(depth+1)} ? {value()} : {value()})"
        if op == 4:
            return f'{choice(["length", "int", "tolower", "toupper"])}({expression(depth+1)})'
        return f'({expression(depth+1)} "@" {expression(depth+1)})'

    def guard():
        if rand(3) == 0:
            return ""
        parts = []
        for _ in range(rand(1, 4)):
            left = field()
            op = choice(["==", "!=", ">", "<", ">=", "<="])
            right = choice([number(), '"' + atom() + '"'])
            parts.append(f"{left} {op} {right}")
        return " && ".join(parts)

    def regex():
        pattern = choice([
            "a", "b", "X", "foo", "abc", "é", "aaa", "beta", "xy", "a+", "[a-c]", "[[:digit:]]",
            "[[:upper:]]", "[0-9]+", "[0-9]{1,3}", "[xyz]", "[^x]", "a|ab", "[[:alpha:]]+", "^foo",
            "a$", "a?", ".*", "x*", "^|$", "a.*b", "[ab]*", "(ab){1,3}", "a+|b*", "",
        ])
        return "/" + pattern + "/"

    mode = seed % 15
    if mode == 0:
        src = "{a=NR;b=NF;print " + ",".join(expression() for _ in range(5)) + "}"
    elif mode == 1:
        ids = sorted(rng.sample(range(1, 24), rand(2, 9)))
        src = "{print " + ",".join("$" + str(i) for i in ids) + "} END{print NR,FNR,NF,$0}"
    elif mode == 2:
        src = guard() + " {print " + ",".join(field() for _ in range(rand(1, 8))) + "}"
    elif mode == 3:
        src = guard() + " {a+=" + field() + ";b-=" + field() + "} END{print a,b,NR,FNR,NF,$0}"
    elif mode == 4:
        key = field()
        src = guard() + " {a[" + key + "]+=" + field() + "} END{for(k in a)print k,a[k]}"
    elif mode == 5:
        src = guard() + " {for(i=1;i<=NF;i++)w[$i]++} END{for(k in w)print w[k],k}"
    elif mode == 6:
        src = choice(["", "!"]) + regex() + " {print} END{print NR,NF,$0}"
    elif mode == 7:
        pattern = regex()
        replacement = choice(['"X"', '"[&]"', '"&&"', '""', r'"\\&"', r'"\\\\z"'])
        src = "{gsub(" + pattern + "," + replacement + ");print} END{print NF,$0}"
    elif mode == 8:
        verbs = [choice("ssdxouiefgGa") for _ in range(rand(1, 6))]
        fmt = "|".join("%" + choice(["", "0", "+", "-", "#", " "]) + str(rand(1, 12)) +
                       choice(["", ".0", ".2", ".6", ".11"]) + v for v in verbs)
        src = '{printf "' + fmt + r'\n", ' + ",".join(field() for _ in verbs) + "}"
    elif mode == 9:
        a, b, d = field(), field(), field()
        relation = choice(["<", "<=", "==", ">", ">="])
        src = (f"function sel(x,y){{return x{relation}y?x:y}} {guard()} "
               f"{{v=sel({a},{b});z+=length({d});x+=({a}+0)*(v+1)/9}} END{{print v,z,x,NR,$0}}")
    elif mode == 10:
        src = (f"BEGIN{{a={number()};for(i={rand(0, 7)};i<{rand(8, 100)};i+={rand(1, 4)})"
               f"{{a+=i*{number()}}} print i,a}}")
    elif mode == 11:
        src = (f"BEGIN{{a={number()};b={number()};for(i=0;i<{rand(2, 20)};i++)"
               f"{{x=a;a=a*b+i/9;b=x*b-a;if(a*a+b*b>{rand(1, 20000)})break}} print i,a,b,x}}")
    elif mode == 12:
        target = "$" + str(rand(1, 6))
        rhs = choice([field(), "toupper($1)", "3.14159", "$2+1", '"x"'])
        src = f'{{OFS=":";{target}={rhs};print NF,$0;NF={rand(0, 8)};print NF,$0}}'
    elif mode == 13:
        src = (f'{{s=$0;print match(s,{regex()}),RSTART,RLENGTH,index(s,"x"),'
               f'tolower(substr(s,{rand(-4, 16)},{rand(-3, 16)}))}}')
    else:
        src = "{a=0;for(i=1;i<=NF;i++){if($i~" + regex() + "){a+=$i+0}} print NR,a,NF}"
    return ["-safe", "-F", sep, src], data, mode in {4, 5}


class Suite:
    def __init__(self, exe, ref, directory):
        self.exe = exe
        self.ref = ref
        self.directory = directory
        self.runs = 0
        self.failures = []
        # The checked binary can also be an instrumented build. A runtime
        # finding must fail the process even when stdout is otherwise right.
        self.env = {
            "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "CAWK_TEST": "from env",
            "ASAN_OPTIONS": "halt_on_error=1", "TSAN_OPTIONS": "halt_on_error=1",
            "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1",
        }

    def call(self, binary, argv, data, env, directory=None, *, timeout=30):
        run = subprocess.run(
            [binary, *argv], input=data, capture_output=True, timeout=timeout,
            env=self.env | env, cwd=directory or self.directory,
        )
        return run.returncode, run.stdout, run.stderr

    def check(self, name, argv, data=b"", *, unordered=False, status=0, env=None, timeout=30):
        if isinstance(data, str):
            data = data.encode("utf-8")
        if isinstance(argv, str):
            argv = [argv]
        env = env or {}
        self.runs += 1
        try:
            expected = self.call(self.ref, argv, data, env, timeout=timeout)
            if expected[0] != status:
                self.failures.append((name, "reference status", expected[0], expected[2][:180]))
                return
            for flags in ([], ["--interpret"]):
                actual = self.call(self.exe, [*flags, *argv], data, env, timeout=timeout)
                left, right = expected[1], actual[1]
                if unordered:
                    left, right = sorted(left.splitlines(keepends=True)), sorted(right.splitlines(keepends=True))
                if (actual[0] != status or left != right
                        or (expected[2] and status == 2 and not actual[2])):
                    self.failures.append((
                        name, flags, f"status {actual[0]}, expected {status}",
                        f"wanted {expected[1][:160]!r}", f"got {actual[1][:160]!r}",
                        f"stderr {actual[2][:180]!r}",
                    ))
                    break
        except subprocess.TimeoutExpired:
            self.failures.append((name, "timeout"))

    def fixtures(self):
        c = self.check
        text = "red 1 2\nblue 3 4\nred 5 6\n"
        c("begin, rules, end", 'BEGIN { print "start" } $1=="red" {s+=$2*$3} END{print NR,s}', text)
        c("default action", "/blue/", text)
        c("null program", "", text)
        c("range including single-line", "/start/,/stop/ {print NR, $0}", "skip\nstart stop\nskip\nstart\nend\nstop\n")
        c("independent ranges", "/a/,/b/{print 1,$0} /b/,/d/{print 2,$0}", "a\nb\nc\nd\n")
        c("next", '{if ($1=="red") next; print $0} END{print NR,FNR,NF,$0}', text)
        c("exit in rule", 'NR==2 {exit 7} END{print NR, $1}', text, status=7)
        c("exit in BEGIN", 'BEGIN {print "a";exit 4} END{print NR;exit 3}', text, status=3)
        c("continue and break", 'BEGIN {for(i=0;i<8;i++){if(i==2)continue;if(i==6)break;print i}}')
        c("do and while", 'BEGIN{i=0; do {i++; if(i<3)continue; print i} while(i<4);while(i) print --i}')
        c("nested conditionals", 'BEGIN{if(0)print "a";else if(1)print "b";else print "c"}')
        c("multiline loop", "BEGIN{for(\ni=1;\n i<4;\n ++i\n)print i}")
        c("multiline array", "BEGIN{a[\n1\n]=3;for(\ni in a\n)print i,a[i]}")
        c("multiline expression", "BEGIN{x=(\n2*3\n); if(x==6\n)print sqrt(\n4\n)}")
        c("multiline function", "function f(\nx,\ny\n){return x+y} BEGIN{print f(\n1,\n2\n)}")
        c("loops without clauses", 'BEGIN{for(;;){i++; if(i>4)break;print i}}')
        c("recursive function", 'function f(n){return n<2?1:n*f(n-1)} BEGIN{print f(10)}')
        c("array parameter chain",
          'function put(a,k,v){a[k]=v} function fill(dest){put(dest,"x",7)} BEGIN{fill(a);print a["x"]}')
        c("local arrays", 'function f(a, local){split(a,local,",");return local[2]} BEGIN{print f("a,b"),f("c,d")}')
        c("scalar parameter", 'function f(x){x+=2;return x} BEGIN{x=1; print f(x),x}')
        c("subscripts and delete", 'BEGIN{a[1,2]="ok";print ((1,2) in a),a[1,2];delete a[1,2]; print length(a);a[3]=4;delete a;print length(a)}')
        c("array iteration", '{a[$1]+=$2} END {for(k in a) print k,a[k]}', text, unordered=True)
        c("increment returns", 'BEGIN{n=1; print n++; print ++n; print --n; print n--; print n; print ++x[1]}')
        c("short circuit", 'BEGIN{x=1; y=0 && ++x; z=1 || ++x; print x,y,z,(y?1:2)}')
        c("precedence", 'BEGIN{print -2^2, 2^3^2, 2^-2, 3+4*5, 8%3,38/2,2 3+4,1?2:3}')
        c("compound operators", 'BEGIN{x=1;x+=2;x*=4;x-=3;x/=2;x^=2;x%=7;print x}')
        c("math builtins", 'BEGIN{print sqrt(4),int(-1.25),exp(1),log(2),sin(.5),cos(.5),atan2(2,3)}')
        c("random seed", 'BEGIN{print srand(42);for(i=0;i<9;i++)printf "%.15g\\n",rand(); print srand(1),rand()}')
        c("scalar comparisons", 'BEGIN{print (0==""), (x==0), (x==""), ("01"==1), ("0"?1:0), (2<"10")}')
        c("numeric strings", '{print $1, $1+0, ($1==0), ($1<2), ($1?1:0), ($5==0)}', "001\n0\n00\n0x12\n1.2e-3\n8xyz\n\n")
        c("string numeric conversions", 'BEGIN{OFMT="%.1f";CONVFMT="%.3f"; print 1,1.23456,"x" 1.23456,1e20}')
        c("format flags", r'BEGIN{printf "%+06d|%-6s|%#x|%o|%*.*f|%g|%.2e|%%\n",3,"hi",27,9,9,3,1.2345,1.23e14,.0123}')
        c("format unsigned", r'BEGIN{print sprintf("%u %.0d %#.0o %#X %c",-2,0,0,255,65)}')
        c("format precision", r'BEGIN{print sprintf("%.17g %.22f %#.4g %.0f %a",1/3,0.1,12,2.5,1.5)}')
        c("math extremes", r'BEGIN{printf "%.17g %.17g %.17g\n",1e-307,4.9406564584124654e-324,1.7976931348623157e308}')
        c("escapes", r'BEGIN{print "A\101\x42\073\q\041",length("a\0b"),"a\0b"}')
        c("strings", 'BEGIN{print length("héllo"), index("héllo","l"), substr("héllo",2,3),toupper("Åβ"),tolower("ÉÜ")}')
        c("byte locale", 'BEGIN {print length("é"),substr("ü",2),toupper("ä")}', env={"LC_ALL": "C"})
        c("FS options", ["-F,", "-v", "n=03", '{print NF,$1,$2,$3,n,n+1}'], "x,,y\n,z,\n\n")
        c("tab convention", ["-Ft", "{print NF,$2}"], "a\tb\n")
        c("strict tab convention", ["--posix", "-Ft", "{print NF,$2}"], "a\tb\ntest\n")
        c("strict environment", ["-Ft", "{print NF,$2}"], "a\tb\ntest\n", env={"POSIXLY_CORRECT": "1"})
        c("FS snapshot", '{FS=":";print NF,$1,$2}', "a:b\nc:d\n")
        c("FS char", ["-F", "", "{print NF,$1,$NF}"], "aéβ\n\n")
        c("FS regex", ["-F", "[,:]+", "{print NF,$1,$2,$3}"], "a,b::c\n,abc,\n")
        c("RS regex", ["-v", "RS=[:;]+", '{print NR,"[" $0 "]"}'], "a:b;;c:d")
        c("paragraph records", ["-v", "RS=", "-F,", '{print NR,NF,$1,$NF}'], "\n\na,b\nc,d\n\n\nx,y\n")
        c("RS byte", ["-v", "RS=;", '{print NR,"[" $0 "]"}'], "one;;two;three")
        c("field rebuild", '{OFS=":"; $2=toupper($2);print $0;NF=4;print $0; NF=1;print $0}', "a b c\nd e f\n")
        c("replace record", '{$0="new 1 2"; print $1,$2,$3,NF; $(NF+1)="x"; print $0}', text)
        c("indirect fields", '{i=1; print $i++, $1, $NF}', "2 3 4\n")
        c("split modes", r'BEGIN{print split(" a  b ",a),length(a),a[2]; print split("a:b,c",b,/[,:]/),b[3];print split("αβ",x,""),x[2]}')
        c("regexp leftmost longest", r'BEGIN{print match("zabb",/a|ab/),RSTART,RLENGTH;print match("a","z"),RSTART,RLENGTH}')
        c("regexp classes", r'/^[[:alpha:]]+[[:digit:]]{2}$/', "a12\n_24\nab44\n")
        c("dynamic regexp", r'BEGIN{pat="a(b|c)+"} $0~pat{print $0}', "aaa\nabbb\nac\n")
        c("negated regexp", r'!/red/ {print}', text)
        c("substitution", r'{print gsub(/[0-9]+/,"[&]"),$0;print sub(/^./,"X",$1),$0}', text)
        c("empty match progress", r'{a=$0;b=$0;print gsub(/x*/,"Y",a),a,gsub(//,"_",b),b}', "xxax\nfoo\n\n")
        c("anchored repeated replacement", r'{gsub(/^|$/,"!");print}', "abc\n\n")
        c("static replacement", r'{gsub(/foo/,"[&]");print} END{print NR,NF,$0}', "foo#foo\n\nfoo")
        c("strict replacement", ["--posix", r'BEGIN{s="x";sub(/x/,"\\\\z",s);print s}'])
        c("getline variable", 'BEGIN{getline x;print x,NR,FNR,NF} {print NR,FNR,$0}', text)
        c("getline record", 'BEGIN{while ((getline)>0) print NR,$1}', text)
        c("environment", 'BEGIN {print ENVIRON["CAWK_TEST"], ARGC, ARGV[1]}')
        c("safe read input", ["-safe", "{print $2}"], text)
        c("safe script input", ["-safe", "-f", "-", "first"], "{print $1}")
        c("safe program file", ["-safe", "-f", "pre.awk"], status=2)
        c("safe after program option", ["-fpre.awk", "--safe"], status=2)
        c("pipe input", r'''BEGIN{cmd="printf 'one\\ntwo\\n'";while((cmd | getline x)>0)print x;print close(cmd)}''')
        c("pipe output", r'BEGIN{print "pipe" | "cat"; print close("cat")}')
        c("system status", r'BEGIN{print system("exit 7")}')
        c("errors in program", 'BEGIN{print (}', status=2)
        c("division by zero", 'BEGIN{print 3/0}', status=2)
        c("bad regexp", '/[abc/', status=2)
        c("missing printf args", 'BEGIN{printf "%s %s","x"}', status=2)
        c("missing script", [], status=2)
        c("missing field separator", ["-F"], status=2)
        c("missing variable option", ["-v"], status=2)
        c("missing program file", ["-f"], status=2)
        c("option terminator", ["--", "-1 {print}"], "one\ntwo\n")
        c("repeated assignments", ["-vx=first", "-v", "x=last", "BEGIN{print x}"])
        c("unknown switch", ["--csv", "{print}"], status=2)
        c("bad variable option", ["-v", "abc", "{print}"], status=2)
        c("negative field", '{print $(-1)}', "a\n", status=2)
        c("negative NF", '{NF=-1}', "a\n", status=2)
        c("missing file", ["{print}", "input-absent"], status=2)
        c("safe output", ["-safe", 'BEGIN {print "x" > "never"}'], status=2)
        c("safe pipe", ["--safe", 'BEGIN {"printf no" | getline x}'], status=2)
        c("safe system", ["-safe", 'BEGIN {if(0)system("exit 0")}'], status=2)
        c("safe read", ["-safe", 'BEGIN {getline x < "not-opened"}'], status=2)
        c("safe argv", ["-safe", 'BEGIN{ARGV[1]="second";ARGC=2} {print}', "first"], status=2)
        c("file output and close",
          'BEGIN{print "first" > "out"; print "second" >> "out";close("out");while((getline z<"out")>0) print z;print close("out")}')
        c("stdout aliases",
          'BEGIN{print 1;print 2>"-";print 3;print 4>>"/dev/stdout";print 5;'
          'print fflush("-"),close("-"),fflush("/dev/stdout"),close("/dev/stdout")}')
        c("empty input path", 'BEGIN{print (getline x<""),x}', status=2)
        c("empty output path", 'BEGIN{print 1>""}', status=2)
        c("same-file read and write",
          'BEGIN{print "a">"pair";print "b">"pair";print (getline x<"pair"),x;print close("pair");'
          'print (getline x<"pair"),x;print close("pair"),close("pair")}')
        c("flush before closing output command",
          'BEGIN{print "A";print "B"|"sort";print "C";print close("sort");print "D"}')
        c("getline key before reading", 'BEGIN{while((getline a[NR])>0) print NR,a[NR-1]}', "a\nb\nc\n")
        c("getline key side effect at EOF",
          'BEGIN{while((getline a[++i])>0) print i,a[i];print i,length(a)}', "a\nb\n")
        c("getline key side effect on missing input",
          'BEGIN{print (getline a[++i]<"missing"),i,length(a)}')
        c("getline path before key",
          'function key(){print "key",++n;return n} function path(){print "path",++n;return "first"}'
          'BEGIN{print (getline a[key()]<path()),n,a[1],a[2]}')
        c("getline missing", 'BEGIN{print (getline x < "no-such-operand"),close("no-such-operand")}')
        c("multi-file", ['{print FILENAME,NR,FNR,$0} END{print NR,FNR}', "first", "second"])
        c("nextfile", ['{print $0;nextfile} END{print NR,FNR}', "first", "second"])
        c("assignments", ['BEGIN{print x} {print x, $0} END{print x}', "x=1", "first", "x=2", "second", "x=3"])
        c("argv edit", ['BEGIN{ARGV[1]="second"} {print FILENAME,$0}', "first"])
        c("repeat -f", ["-f", "pre.awk", "-fbody.awk", "first"])
        c("script from stdin", ["-f", "-", "first"], "{print toupper($1)}")
        c("wide line", '{print $1,length($2),NF} END{print NR}', b"key " + b"x" * 1_050_000 + b"\nend ok")
        c("chunk tail", '{ s += $3 } END {print NR,FNR,s,NF,$0}', b"0 tag 3 \n" * 130_000 + b"last tag 7")
        c("empty file", '{s += $2} END {print NR,FNR,NF,"["s"]"}', b"")
        c("uneven projection", '{print $4,$1,$2,$2,$0} END{print NR,NF,$0}', b"\t \ta\t b  c  d\n\nx")
        c("mixed filter", ['$3 > 5 && $1 != "bad" {print $1,$3}'], "x a 3\nbad b 7\nok c 8\ny a word\n")
        c("multiple reductions", ['-F,', '{a+=$2; b-=$1} END{print NR,a,b}'], "1,20\n-2,1e3\n,abc\n")
        c("format projection", r'{printf "%-6s | %04d | %.2f\n",$1,$2,$3}', "café 10 2.675\nx -2 1.0\n")

    def language_edges(self):
        c = self.check
        c("integer zero sign",
          r'{printf "%a %g %.17g\n",int($1),int($1),int($1)}', "-.25\n-0\n-1.25\n-1e-12\n")
        c("integer zero in compiled row", r'{x=int($1)} END{printf "%a\n",x}', "-.125\n")
        c("BSD random seed boundaries",
          r'{print srand($1);for(i=0;i<10;i++)printf "%.0f\n",rand()*2147483648}',
          "0\n-1\n-3.8\n2\n2147483647\n2147483648\n2147483649\n4294967295\n4294967296\n4000000000\n")
        c("unicode escapes", r'BEGIN{print "\u41x", "\u1f603", "\u03b1\u00df", "\uD800", "\u00000041b"}')
        c("unicode in option", ["-v", r"text=\u20ac", "BEGIN{print text,length(text)}"])
        c("regexp escape literals",
          r'BEGIN{print ("A"~/\x41/), ("x"~/\056/), ("."~"\\u002e"), ("w"~/\w/), ("4"~/\d/)}')
        c("regexp bracket escapes", r'/[\x5b\055\135]/', "a\n-\nx[]y\nb\n")
        classes = "alnum alpha blank cntrl digit graph lower print punct space upper xdigit".split()
        expr = "{print " + ",".join(f"($0~/[[:{cls}:]]/)" for cls in classes) + "}"
        runes = "é\nÉ\nß\n中\nβ\n🙂\n→\n١\n１\n\u3000\n\u00a0\n\t\n \n3\nA\n!\n\x1f\n"
        c("regexp UTF-8 classes", expr, runes)
        c("regexp byte classes", expr, runes, env={"LC_ALL": "C"})
        malformed = (b"a\xc0\x80b\n\xf4\x90\x80\x80\n\xed\xa0\x80\n\xc0\xaf\n"
                     b"\xf4\x8f\xbf\xbf\n\xc2\n\xfe\xff\n")
        c("invalid UTF-8 classes", expr, malformed)
        c("invalid UTF-8 characters",
          r'{print length($0), index($0,"b"), ($0~/^..$/), ($0~/[^a]/), gsub(/./,"+"), $0}',
          malformed)
        boundaries = b"\xe2\x82\xac\n\xe2\x82\xac\x82\n\xe2\x82abc\n\x82\n"
        byte_index = r'{print index($0,"\x82"),index($0,"\xe2"),index($0,"\xac")}'
        c("malformed index boundaries", byte_index, boundaries)
        c("byte index boundaries", byte_index, boundaries, env={"LC_ALL": "C"})
        c("malformed literal filter", r'/\x82/', boundaries)
        c("malformed literal substitution", r'{gsub(/\xe2/,"!");print}', boundaries)
        c("malformed ERE class",
          r'{print ($0~/[\x82]/),($0~/[\xe2]/),($0~/[\xac]/)}', boundaries)
        c("malformed ERE repetition",
          r'{print ($0~/\x82+/),($0~/\xe2+/),($0~/\xac+/)}', boundaries)
        c("malformed match offset", r'{print match($0,/\x82/),RSTART,RLENGTH}', boundaries)
        c("literal ERE precedence",
          r'{print ($1~/a/ !$2), ($1~/a/ == 1), ($1!~/a/ $2), ($1~"a" $2)}',
          "abc 0\nabc 1\n0 1\n0 0\na1 1\n")
        c("parenthesized ERE arithmetic", r'{print (($1~/a/) + 2)}', "abc\nxyz\n")
        c("unparenthesized ERE arithmetic", r'{print ($1~/a/ + 2)}', "abc\n", status=2)
        c("subscript as field index",
          '{f[1]=1; f[2,3]=2; print $f[1]++, $f[2,3]--, f[1], f[2,3], $0}',
          "10 20 30\nabc xyz 0\n")
        c("regexp ERE groups", "/a(?:b)/", "ab\n", status=2)
        c("regexp ERE flags", "/(?i)ab/", "AB\n", status=2)
        c("regexp ERE empty repetition", r'{print ($0~/^a++$/), ($0~/^a**$/), ($0~/^a*+$/)}',
          "a\n\nabc\naaa\n")
        c("regexp reversed range", r'{s=$0;print gsub(/[br-Uc]/,"!",s),s}', "abr-Ucx\n")
        c("regexp reversed only", r'{s=$0;print gsub(/[z-a]/,"!",s),s}', "abczxy\n")
        c("regexp reversed complement", r'{s=$0;print gsub(/[^z-a]/,"!",s),s}', "abczxy\n")
        c("dynamic reversed range", r'{print split($2,a,"[" $1 "]"),a[1],a[2]}', "aX-Bz abcdz\n")
        c("regexp ERE malformed interval", r'/^a{1q}$/', "a{1q}\naaa\n")
        c("repeated dynamic patterns",
          r'{p="^" NR "$"; s=$0; a+=match(s,p);b+=gsub(p,"<&>",s)} END{print a,b,s}',
          "".join(f"{i}\n" for i in range(1, 260)))
        c("regexp slash in bracket", r'/[x\/y]/', "x\n--\n/\ny\n")
        c("literal regex slash", r'/a\/b/', "a/b\naaa\n")
        c("unescaped bracket delimiter", "/[a/b]/", "a/b\n", status=2)
        c("dynamic bracket slash", r'$0~"[a/b]"', "a/b\nxyz\n")
        c("bare string statement", 'BEGIN{"unused"}', status=2)
        c("grouped string expression", 'BEGIN{("ok");"a" "b";print 3}')
        c("continued CRLF program", "BEGIN { print 11,\\\r\n 22 }")
        c("power aliases", "BEGIN{x=2; x**=5; print 3**2**2, x, -2**2, 4**-2}")
        c("strict power aliases", ["--posix", "BEGIN{print 2**3}"], status=2)
        c("implicit prefix concat", 'BEGIN{x=3;y=7; z=(x)++y; print x,y,z,"k" --j,1++k}')
        c("invalid grouped increment", "BEGIN{(x)++}", status=2)
        c("conditional assignment", "BEGIN{if(1&&x=2)print x; if(0||x+=2)print x; print (3<y=7),y}")
        c("double indirection", '{a=1; v=$$a++++;print v,$0}', "3 4 7 8\n2 5 9\n")
        c("tuple membership operand",
          'BEGIN{a[1,2]=1;print 1+(1,2) in a,!(1,2) in a; print 1,(1,2) in a+3}')
        c("tuple membership inside print", 'BEGIN{a[1,2]=1; print ((1,2) in a)}')
        c("list outside membership", 'BEGIN{print "skipped";if(0)x=(1,2)}', status=2)
        c("outer print list", 'BEGIN{print (1,2) in a}', status=2)
        c("nested print list", 'BEGIN{print ((1,2))}', status=2)
        c("numeric conversion at record rebuild",
          '{$1=1/3;CONVFMT="%.3f";print $0;CONVFMT="%.7f"}', "x y\nx z\n")
        c("assignment order",
          'function key(){print "key";return 1} function val(){print "val";return 3}'
          'BEGIN{print target[key()]+=val(),target[1]}')
        c("extra argument side effects",
          "function first(a){return a} BEGIN{print first(4,++x),x}")
        c("function name collision", "function f(f){return f} BEGIN{print f(1)}", status=2)
        c("function as scalar", "function f(){return 3} BEGIN{if(0)print f}", status=2)
        c("next inside function", "function f(){next} {f()}", "input\n", status=2)
        c("nextfile inside function", "function f(){nextfile} {f()}", "input\n", status=2)
        c("array length argument",
          "function size(a){return length(a)} BEGIN{a[1]=4;a[2]=7;print size(a),size(123)}")
        c("array in arithmetic",
          "function plus(a){return a+1} BEGIN{x[5]=2;print plus(x)}", status=2)
        c("scalar in array parameter",
          "function get(a){return a[1]} BEGIN{x[1]=2;print get(x);print get(3)}", status=2)
        c("getline then function", "function label(){return 9} BEGIN{print getline label(),NR,$0}", "line\n")
        c("computed assignment addresses",
          'BEGIN{i=1; a[i++] = i*10; a[i++] = a[i++] = i; print i,a[1],a[2],a[3]}')
        c("compound assignment addresses",
          'BEGIN{i=1; a[i++] += i++; a[i++] *= i++; print i,a[1],a[2],a[3],a[4]}')
        c("computed field assignment", '{$NF=($0="x");print "["$0"]"}', "a b c\n")
        c("uninitialized assignment destination",
          'BEGIN{i=1; a[i++]=(1 in a)+length(a);print i,a[1],length(a)}')
        c("NF retains string form",
          '{NF="02x";print NF,"["$0"]"; $1="x"; print NF,$0; NF=1.9; print NF,$0}', "a b c\n")
        c("numeric NR and FNR", "BEGIN{NR=2.7} {print NR,FNR; NR=5.4; FNR=-2.6}", "a\nb\n")
        c("text NR", 'BEGIN{NR="3.14x";print NR} {print NR}', "a\nb\n")
        c("empty printf", "BEGIN{printf; print 1}")
        c("custom conversion formats",
          'BEGIN{x=876.543;CONVFMT="v=%.3f%%";OFMT="%% %s";print x "",x;CONVFMT="x%cy";print x ""}')
        c("Unicode numeric length in expression", 'BEGIN{CONVFMT="é%.1f"}{x=length($1+.2)}END{print x}', "1\n")
        c("custom format literal", 'BEGIN{x=1.5;CONVFMT="fixed";OFMT="";print x "", "[" ,x, "]"}')
        c("unsigned and wide signed values",
          r'BEGIN{printf "%d %u %x %o\n",1e19,1e19,1e19,1e19;printf "%i %u %x\n",1e30,-1e19,2^64}')
        c("hex rounding across binades",
          r'BEGIN{printf "%.0a %.1a %.3A %a %.2a\n",.75,1.96875,1.999999,5e-324,1.7976931348623157e308}')
        c("hexadecimal field padding", r'BEGIN{printf "%+012.1a %010.0A %#010x",-1.5,.75,12}')
        c("signed zero", r'BEGIN{printf "%f %f %f %f\n",-0,0/-1,-1*0,"-0"}')
        c("non-finite numbers",
          r'BEGIN{printf "%f %g %d %u\n","-nan","+inf",2^1024,-(2^1024); print -log(-1),sqrt(-1)}')
        char_fmt = 'BEGIN{printf "%c|%c|%c|%c|%c|%c|%c|%c|%c", -1,233,55296,1114111,1114112,1114367,1e19,2^64,2^1024}'
        c("character code limits", char_fmt)
        c("byte character limits", char_fmt, env={"LC_ALL": "C"})
        c("invalid uppercase decimal format", 'BEGIN{printf "%D",42}', status=2)
        c("invalid uppercase octal format", '{printf "%O",$1}', "7\n", status=2)
        c("truncated format", r'BEGIN{printf "hello %% %04",9}')
        c("printf output before failure", r'BEGIN{print 4;printf "%d %d",1}', status=2)

    def plan_edges(self):
        c = self.check
        # Shift every separator and literal through all positions of a
        # vector block. Include intervening blank records and no final LF.
        lines = []
        for i in range(135):
            marker = "ABCDE" if i % 4 else "AABCDX"
            lines.append(" " * (i % 5) + "q" * i + marker + "\t  " + str(i) + " p  t\t z")
            if i % 19 == 0:
                lines.extend(["", " \t "])
        data = "\n".join(lines)
        c("sparse field offsets", '{print $1,$2,$4,$5,$8} END{print FNR,NR,NF,$0}', data)
        c("custom projection suffixes", r'{printf "%s|%s@%s\n",$1,$2,$4}', data)
        c("repeated projection", r'{print $4,$1,$1,$3,$0}', data)
        c("sparse TSV offsets", ["-F", r"\t", '{print $1,$9,$12,$27}'],
          "\n".join("\t".join([str(i)] * i) for i in range(80)))
        c("separators past missing fields", ["-F,", "{print $3,$4,$11,$1,$2}"], ",,\n1,2,,\n,,,,,,\na,")
        c("literal hit offsets", "/ABCDE/; END{print NR,FNR,NF,$0}", data)
        c("literal first and last byte collision", "/AABCE/; END{print NR,FNR,NF,$0}", data)
        c("literal inverse offsets", "!/ABCDE/ { print } END{print NR,$0}", data)
        c("literal high density", "/q/", data)
        c("literal repeated first and last", "/statSas/", "s" * 6000 + "statSas\nstatSa\n")
        c("literal boundary sparse", "/needle/;END{print NR,FNR,NF,$0}", b"w\n"*600_000+b"needleneedle\nneedle")
        c("literal dense changing density", "/abc/;END{print NR,FNR,NF,$0}", b"abc\n"*275_111+b"word\n"*4000+b"abc")
        c("literal complement sparse", "!/needle/;END{print NR,FNR,NF,$0}", b"w\n"*270_000+b"needle\nlast")
        c("direct buffered output", r'BEGIN{print "first"} {print $0} END{print NR,FNR,NF,$0}',
          b"a\n"*270_000+b"end")
        c("direct output with multiple files", ["{print}", "first", "-", "second"], b"x"*280_000)
        # Exercise every position in a packed field mask, including
        # partial final vectors and a last line without a newline.
        rows = ["", " \t "]
        for shift in range(130):
            rows.append(" " * shift + "1\t2  3\t4 5 6\t7 8\t9 10")
            rows.append("11 " + "\t" * shift + "12 13 " + "0" * shift + "14")
            rows.append("15\t16 " + " " * shift)
        columns = "\n".join(rows)
        for field in (1, 2, 3, 4, 7, 8, 9, 14):
            c(f"sum at shifted column {field}",
              "{sum+=$" + str(field) + "}END{print sum,NR,FNR,NF,$0}", columns)
        c("column sum with empty input", '{sum+=$3}END{print "[" sum "]", NR, NF}', "")
        c("column sum across chunks", '{sum+=$3}END{print sum,NR,NF,$0}',
          "1 2 3\n" * 60_000 + " " * 285_000 + "4 5 6\n\n7 8 9")
        c("wide whitespace stride", "{print $3,$7,$8,$10,$14}", ("\t"*195 + "a "+"b "*25+" " *96+"end\n")*6)
        c("direct grouped whitespace", "{s+=$9}END{print s,NR}", ("\t"*201 + "3 " *9+"x\n1\n\n")*30)
        c("literal long needle", "/" + "q" * 72 + "A/", data)
        c("literal replacement offsets", r'{gsub(/ABCDE/,"<&>"); print} END{print NR,NF,$0}', data)
        c("regex class after prefix", "/ABC[D][E]/", data)
        c("regex class fallback", "/abc[[:alpha:]]/", "abcβ\nabcZ\nabc\n")
        c("sparse regex no end newline", "!/needle/ {print} END{print NR,FNR,$0}", "needle\n\ntext\nneedle\nlast")
        c("string numeric edge cases", ["-F,", r'{printf "%+.17g %.6f %d %u\n",$1,$1,$1,$1}'],
          "\n".join(x + ",padding" for x in (
              "", "+0", "-0", ".0", ".", ".1234567", "0.000001", "0000001.", "99999999", "1234.567",
              "12.3.45", "1e-2", "  30002 ", "7e+3x", "7.3.5", "1e19", "nan", "2e500", "-inf", "-InfINITY", "-nan",
              "+nanfoo", "-inf more", "0e-500", "1e-400", "5e-324", "\t-01")))
        c("group count keys", ["-F,", "{n[$1]++} END{for(k in n) print k,n[k]}"],
          "\n".join(c * j + ",next" for c in "abcé" for j in range(40)) * 7, unordered=True)
        c("grouped count and sum", "{n[$1]++;a[$1]+=$2} END{for(k in n)print k,n[k],a[k]}",
          "x 2\n13 -1\nx 0.1\n3.1415 32\n13 2\n", unordered=True)
        c("array in two files", ["{n[$1]++} END{for(k in n) print k,n[k]}", "first", "second"],
          unordered=True)
        c("word loop counter", "{for(i=1;i<=NF;i++)w[$i]++} END{print i,NR,NF,length(w)}", data)
        c("word loop empty last row", "{for(i=1;i<=NF;i++)w[$i]++} END{print i,NR,NF,length(w)}", "a b c\n\n")
        c("word grouping terminal key only", "{for(i=1;i<=NF;i++)w[$i]++}END{for(k in w)print k}",
          "a b\tb 1\n01 10000 abc\n", unordered=True)
        c("scalar registers",
          'function mx(x,y){return x<y?y:x} function step(v,t){t=(v-avg);avg+=t/NR;ss+=t*(v-avg)}'
          'NR==1{label=$1} $2>0{a=$2+0;b=$3+0;c=mx(a,b);step(c)} END{print label,avg,ss,a,b,c,NR}',
          "a 3 2\nb 7 6\nx 0 3\ny 8 10")
        c("register values crossing chunks", 'NR==1{a=$1} NR>1{b=$3;c=length($2)} END{print a,b,c,NR}',
          b"first 0 ok\n" + b"s " + b"q" * 1_080_000 + b" last\n")
        c("pure inline function", 'function f(x,y){return x>y?x:y} {a=f($1,$2);t+=length(a)} END{print t,a}',
          "2 10\n09 8\nx 2\na aa\n1 01\n")
        c("loop scaling", "BEGIN{for(i=-9;i<45;i+=3)s+=i*7;print s,i}")
        c("loop zero trip", 'BEGIN{s="old";for(i=5;i<1;i++)s+=i*3;print i,s}')
        c("loop comparison early exit",
          'BEGIN{x=2;for(i=0;i<30;i++){y=x;x=x*x-.1;if(x*x+y*y>1000)break} print i,x,y}')
        c("loop floats", 'BEGIN{for(i=.25;i<17;i+=.5)s+=i*.125;print i,s}')
        c("inclusive zero bounds", 'BEGIN{for(i=0;i<=0;i++)x+=i;for(j=0;j>=0;j--)y+=j;print i,x,j,y}')
        c("descending stride", 'BEGIN{lo=-4;for(i=8;i>=lo;i-=3)s+=i*3;print s,i}')
        c("reversed induction sides", 'BEGIN{hi=8;for(i=1;hi>=i;i+=2)s+=i;print s,i}')
        c("descending fractions", r'BEGIN{for(i=9.75;1<i;i-=.5)s+=i*.1;printf "%.17g %g\n",s,i}')
        c("zero iterations leave variable untouched",
          'BEGIN{for(i=1;i>=4;i--)s+=i*2;print "["s"]",i}')
        c("precision fallback",
          r'BEGIN{k=9e14;for(i=18;1<=i;i-=2)s+=i*k;printf "%.17g %.17g\n",s,i}')
        c("changing limit stays interpreted", 'BEGIN{n=10;for(i=1;n>=i;i++){s+=i;n-=1}print i,n,s}')
        c("loop alias", 'BEGIN{for(i=1;i<7;i++)x+=i*i; print i,x}')
        c("loop over mutable bound", 'BEGIN{n=12;for(i=0;i<n;i++){s+=i;n--}print i,n,s}')
        c("count missing final LF", 'END{print NR,FNR,NF,$0}', "\n\nlast")
        c("last line gsub without print", '{gsub(/a/,"[&]")} END{print NR,$0,NF}', "a\nba")
        c("per-file separator change", ['{print $1,$2} END{print NR,FNR,$0}', "first", "FS=e", "second"])

    def arithmetic(self):
        r = random.Random(0xCA77)
        # Many expressions per process, with finite nonzero denominators.
        for i in range(8):
            lines = []
            for _ in range(40):
                a, b, d = (r.randrange(1, 800) for _ in range(3))
                op = r.choice(["+", "-", "*", "/", "%"])
                test = r.choice(["<", ">", "<=", ">=", "==", "!="])
                lines.append(f'printf "%.12g %d\\n", ({a}+{b}/7) {op} {d}, ({a} {test} {b})')
            self.check(f"generated arithmetic {i}", "BEGIN{\n" + "\n".join(lines) + "\n}")

    def streams(self):
        c = self.check
        c("large NR in reduction", 'BEGIN{NR=9007199254740991} {s+=$1} END{print NR,s}', "1\n2\n3\n4\n5\n")
        c("large NR in row expression", 'BEGIN{NR=1e16}{x=NR+1;y=FNR+2}END{print NR,x,y}', "a\nb\nc\nd\n")
        c("large counter assignment", 'NR==1{FNR="9007199254740991"} {print NR,FNR}', "a\nb\nc\nd\n")
        c("sparse argv",
          ['BEGIN{delete ARGV[1];ARGV[999]="first";ARGV[1001]="second";ARGC=1002} {print FILENAME,$0}',
           "first"])
        c("noncanonical argv",
          ['BEGIN{delete ARGV[1];ARGV["05"]="absent";ARGV["+6"]="absent";ARGV[7]="first";ARGC=8} {print}',
           "first"])
        c("anchor stays at file start", r'BEGIN{RS="^a|b"} {print NR,"["$0"]"}', "aaabbaa")
        c("nullable separator", r'BEGIN{RS="a*"} {print NR,"["$0"]"}', "aaabbaac")
        c("end anchor", r'BEGIN{RS="(abc|c)$"} {print NR,"["$0"]"}', "aabccbaabc")
        c("mixed separators", r'BEGIN{RS=";";getline;print $0;RS="\n"} {print $1}',
          "header;first a\nsecond b\nthird")
        c("mixed separators across read", r'BEGIN{RS=";";getline;print $0;RS="\n"} {s+=$1} END{print NR,s}',
          b"header;" + b"1 " + b"a" * 1_050_000 + b"\n2\n")
        c("wide non-newline record", r'BEGIN{RS=";"} {print NR,length($0)}',
          b"hello;" + b"a" * 2_100_000 + b";done")
        c("paragraph boundary", r'BEGIN{RS=""} {print NR,length($0)}',
          b"a" * 1_048_575 + b"\n\nb\n\n\nlast\n")
        c("literal boundary", r'BEGIN{RS=":::"} {print NR,length($0)}',
          b"a" * 1_048_574 + b":::b::::::last")
        c("multibyte boundary", r'BEGIN{RS="é+"} {print NR,length($0)}',
          "a" * 1_048_575 + "ééébélast")
        c("pipe record separator", r"""BEGIN{RS=";";cmd="printf 'x;y;z'";while((cmd|getline x)>0)print x;print close(cmd)}""")
        # As in macOS AWK, a command launched in BEGIN can read stdin
        # before the AWK input loop consumes it.
        for name, src, expected in [
            ("system input", 'BEGIN{print system("cat")}END{print NR}', b"x\ny\n0\n0\n"),
            ("pipe input before first record",
             'BEGIN{while(("cat"|getline x)>0)print x;print close("cat")}END{print NR}',
             b"x\ny\n0\n0\n"),
        ]:
            self.runs += 1
            for flags in [[], ["--interpret"]]:
                result = self.call(self.exe, [*flags, src], b"x\ny\n", {})
                if result[:2] != (0, expected):
                    self.failures.append((name, flags, result))
                    break
        # Keep the producer open until the first separator is processed.
        # The second write supplies the rest without a trailing newline.
        for name, src, chunk, rest in [
            ("stdin byte", 'BEGIN{RS=";"} {print $0;fflush()}', b"x;", b"y;z"),
            ("stdin literal", 'BEGIN{RS="::"} {print $0;fflush()}', b"x::", b"y::z"),
            ("stdin expression", 'BEGIN{RS="[,:];"} {print $0;fflush()}', b"x,;", b"y:;z"),
            ("input pipe", 'BEGIN{RS=";";while(("cat"|getline x)>0){print x;fflush()}exit close("cat")}',
             b"x;", b"y;z"),
        ]:
            self.runs += 1
            with subprocess.Popen([self.exe, src], cwd=self.directory, env=self.env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
                try:
                    p.stdin.write(chunk)
                    p.stdin.flush()
                    ready = select.select([p.stdout], [], [], 5)[0]
                    if not ready or os.read(p.stdout.fileno(), 2) != b"x\n":
                        self.failures.append((name, "no complete first record while input is open"))
                        p.kill()
                        continue
                    tail, error = p.communicate(rest, timeout=5)
                    if (p.returncode, tail, error) != (0, b"y\nz\n", b""):
                        self.failures.append((name, p.returncode, tail, error))
                except (BrokenPipeError, subprocess.TimeoutExpired) as exc:
                    p.kill()
                    self.failures.append((name, str(exc)))
        # An earlier live alternative can still outrank a complete match at
        # a read boundary.
        checks = [
            ("extend alternative", 'BEGIN{RS="a|a.*z"}{print NR,length($0)}',
             b"x" * 1_048_571 + b"abbbbcdzdone", b"1 1048571\n2 4\n"),
            ("earlier alternative", 'BEGIN{RS="a.*z|b"}{print NR,length($0)}',
             b"x" * 1_048_571 + b"abbbbcdzdone", b"1 1048571\n2 4\n"),
            ("sparse large argc", 'BEGIN{ARGC=1e15}{print}', b"ok\n", b"ok\n"),
        ]
        for name, src, data, expected in checks:
            self.runs += 1
            for flag in [[], ["--interpret"]]:
                result = self.call(self.exe, [*flag, "-safe", src], data, {})
                if result[:2] != (0, expected):
                    self.failures.append((name, flag, result))
                    break

    def options(self):
        for name, long_flag, short_flag, required in [
            ("help", "--help", "-h", (b"usage: cawk", b"-safe", b"--posix", b"--interpret")),
            ("version", "--version", "-V", (b"cawk ",)),
        ]:
            self.runs += 1
            status, text, error = self.call(self.exe, [long_flag], b"", {})
            short = self.call(self.exe, [short_flag], b"", {})
            if (status != 0 or error or any(term not in text for term in required)
                    or short != (status, text, error)):
                self.failures.append((name, status, text[:140], error[:140]))

    def diagnostics(self):
        # Two files, with no LF at the end of the first. Source lines are
        # relative to each file and runtime errors identify the input record.
        (self.directory / "defs.awk").write_text('# definitions\nBEGIN{OFS=":"}', encoding="ascii")
        (self.directory / "rows").write_text("a 2\nb 0\nc 3\n", encoding="ascii")
        cases = [
            ("missing operand", "BEGIN{print 1+\n}", "1+", "expected expression"),
            ("undefined call", "BEGIN{print missing(5)}", "missing", "undefined function missing"),
            ("unterminated string", 'BEGIN{\n "unfinished', "unfinished", "unterminated string"),
            ("multi-line call", "BEGIN{\n missing(\n 7\n )\n}", "missing", "undefined function missing"),
            ("malformed ERE", "/foo(/ {print}", "/foo(/", "invalid regular expression"),
            ("field index", "{print $(-2)}", "$(-2)", "field index out of range (rows record 1)"),
            ("division", "{print 2/$2}", "2/$2", "division by zero (rows record 2)"),
            ("inside function", "function q(x){\n return 3/x\n}\n{print q($2)}",
             "3/x", "division by zero (rows record 2)"),
        ]
        for name, body, marker, text in cases:
            self.runs += 1
            source = "# main\n\n" + body + "\n"
            (self.directory / "main.awk").write_text(source, encoding="ascii")
            line = source.count("\n", 0, source.index(marker)) + 1
            expected = f"main.awk:{line}: {text}".encode("ascii")
            for flags in [[], ["--interpret"]]:
                argv = [*flags, "-f", "defs.awk", "-f", "main.awk", "rows"]
                code, _, error = self.call(self.exe, argv, b"", {})
                if code != 2 or expected not in error:
                    self.failures.append((name, flags, code, expected, error[:180]))
                    break

        self.runs += 1
        src = 'BEGIN{print "err">"/dev/stderr"; print close("/dev/stderr"),fflush("/dev/stderr")}'
        for flags in [[], ["--interpret"]]:
            result = self.call(self.exe, [*flags, src], b"", {})
            if result != (0, b"-1 0\n", b"err\n"):
                self.failures.append(("standard error alias", flags, result))
                break

    def output_errors(self):
        # The published error status includes a closed stdout pipe. Closing
        # the read end before launch makes the failure deterministic.
        cases = [
            ("broken pipe on exit", 'BEGIN{print "text"}', b""),
            ("broken pipe on flush", 'BEGIN{print "text";fflush()}', b""),
            ("broken pipe on block write", "{print}", b"x" * 280_000 + b"\n"),
        ]
        for name, src, data in cases:
            self.runs += 1
            for flags in [[], ["--interpret"]]:
                reader, writer = os.pipe()
                os.close(reader)
                with os.fdopen(writer, "wb") as output:
                    p = subprocess.run([self.exe, *flags, "-safe", src], input=data, stdout=output,
                                       stderr=subprocess.PIPE, cwd=self.directory, env=self.env, timeout=10)
                if p.returncode != 2 or not p.stderr:
                    self.failures.append((name, flags, p.returncode, p.stderr[:120]))
                    break

        self.runs += 1
        for flags in [[], ["--interpret"]]:
            # The child exits without draining its stdin. Write more than
            # pipe capacity so a reader closing early is always observable.
            src = '{print | "exit 7";close("exit 7")}'
            result = self.call(self.exe, [*flags, src], b"x" * 1_048_576 + b"\n", {})
            if result[0] != 2 or b"write error on pipe" not in result[2]:
                self.failures.append(("command stopped reading", flags, result[0], result[2][:160]))
                break
        self.runs += 1
        # Keep the named pipe open for the first write, close its read
        # end and then release the writer for the second write.
        fifo = self.directory / "fifo"
        os.mkfifo(fifo)
        try:
            src = 'BEGIN{print "start">"fifo";print "ready";fflush();getline x;print x>"fifo"}'
            for flags in [[], ["--interpret"]]:
                with subprocess.Popen([self.exe, *flags, src], cwd=self.directory, env=self.env,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
                    reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
                    try:
                        ready = select.select([p.stdout], [], [], 5)[0]
                        if not ready or os.read(p.stdout.fileno(), 6) != b"ready\n":
                            self.failures.append(("named pipe not ready", flags))
                            p.kill()
                            break
                    finally:
                        os.close(reader)
                    try:
                        _, error = p.communicate(b"second\n", timeout=5)
                    except subprocess.TimeoutExpired:
                        self.failures.append(("named pipe did not exit", flags))
                        p.kill()
                        break
                    if p.returncode != 2 or b"write error on file fifo" not in error:
                        self.failures.append(("named pipe closed", flags, p.returncode, error[:160]))
                        break
        finally:
            fifo.unlink()

    def independent(self):
        # bawk 0.1.1 loses the repetition bounds on some groups, and using
        # a rounded quotient for % can discard the whole remainder.
        checks = [
            ("bounded ERE alternation",
             'BEGIN{s="aabbbbaa";print match(s,/(a|b){1,3}/),RLENGTH,'
             'match(s,/[ab]{1,3}/),RLENGTH,match(s,/(a|b){2}/),RLENGTH}',
             b"", b"1 3 1 3 1 2\n"),
            ("bounded nullable group", r'/^(a?){2}$/', b"\na\naa\naaa\n", b"\na\naa\n"),
            ("very large record count", r'BEGIN{NR=1e20}{s+=$1}END{printf "%.17g %.17g\n",NR,FNR}',
             b"1\n2\n3\n", b"1e+20 3\n"),
            ("very negative file count", r'NR==1{FNR=-1e20} END{printf "%.17g %.17g\n",NR,FNR}',
             b"1\n2\n3\n", b"3 -1e+20\n"),
            ("cross integer cursor boundary", r'BEGIN{NR=9223372036854774784} {s+=$1}END{printf "%.0f\n",NR}',
             b"1\n" * 1100, b"9223372036854775808\n"),
            ("integer length modifiers",
             r'BEGIN{printf "%ld %lld %hd %hhd %zd %td %jd\n", 7,7,7,7,7,7,7}',
             b"", b"7 7 7 7 7 7 7\n"),
            ("field numeric precision",
             r'BEGIN{OFMT="%.2f";CONVFMT="%.4f"}{$1=1.234567;print $1;printf "%.6f\n",$1}',
             b"x\n", b"1.23\n1.234567\n"),
            ("large remainder", 'BEGIN{a=1e18;a%=7;print a,1e20%7,1e27%3}',
             b"", b"1 2 1\n"),
            ("extreme remainder", r'BEGIN{printf "%.17g %.17g\n", 1e308%1e-307,4.1%.1}',
             b"", b"4.3498445546245623e-308 0.099999999999999423\n"),
        ]
        for name, src, data, expected in checks:
            self.runs += 1
            for flag in [[], ["--interpret"]]:
                result = self.call(self.exe, [*flag, "-safe", src], data, {})
                if result[:2] != (0, expected):
                    self.failures.append((name, flag, result))
                    break

    def upstream(self, corpus):
        # These are the only reviewed scripts that need ordinary AWK I/O.
        # They write relative files or feed test data to sort or cat. The
        # dynamic command in p.49 is unreachable on the pinned country data.
        ordinary = {
            "p.47", "p.48", "p.49", "p.50", "t.in", "t.in1", "t.match1",
            "t.pipe", "t.redir1", "tt.06", "tt.16", "tt.big",
        }
        countries = corpus["test.countries"]
        if any(line.lstrip().startswith(b"include") for line in countries.splitlines()):
            raise ValueError("unexpected include record in test.countries")
        generated_dir = self.directory / "upstream"
        awkdata.generate(generated_dir, rows=120)
        log = (generated_dir / "awk-log.txt").read_bytes()

        def run(binary, flags, name, source):
            if name.startswith("p."):
                inputs = [("test.countries", countries)] * 2
            elif name.startswith("t."):
                inputs = [("test.data", corpus["test.data"])]
            else:
                inputs = [("log", log)]
            if name not in ordinary:
                flags = [*flags, "-safe"]
            with tempfile.TemporaryDirectory(dir=generated_dir) as tmp:
                path = Path(tmp)
                for filename, data in inputs:
                    (path / filename).write_bytes(data)
                args = [*flags, "--", source, *(filename for filename, _ in inputs)]
                status, out, err = self.call(binary, args, b"", {"LC_ALL": "C"}, path)
                files = {p.name: p.read_bytes() for p in path.iterdir()}
                return (status, normalize_upstream(name, out), files), err

        before = len(self.failures)
        total = 0
        for name, data in sorted(corpus.items()):
            if not name.startswith(PROGRAM_PREFIXES):
                continue
            total += 1
            self.runs += 1
            source = data.decode()
            if name == "t.match1":
                # Capture the diagnostic stream in the temporary directory.
                source = source.replace('"/dev/tty"', '"recorded-terminal"')
            try:
                expected, error = run(self.ref, [], name, source)
                if expected[0] != {"t.exit": 1, "t.exit1": 2}.get(name, 0):
                    self.failures.append((name, "reference status", expected[0], error[:160]))
                    continue
                for flags in [[], ["--interpret"]]:
                    result, error = run(self.exe, flags, name, source)
                    if result != expected:
                        self.failures.append((name, flags, result[0], result[1][:160],
                                              "expected", expected[1][:160],
                                              "files differ", result[2] != expected[2], error[:160]))
                        break
            except subprocess.TimeoutExpired:
                self.failures.append((name, "timeout"))
        print(f"One True AWK: {total - len(self.failures) + before}/{total} cases passed")

    def tables(self, cases):
        matched = 0
        reference = 0
        for name, args, case in cases:
            self.runs += 1
            try:
                result = self.call(self.exe, args, case.data, {})
                interpreted = self.call(self.exe, ["--interpret", *args], case.data, {})
                other = self.call(self.ref, args, case.data, {})
                expected = (0, case.expected)
                same = other[:2] == expected
                reference += int(same)
                if result[:2] != expected or interpreted[:2] != expected:
                    self.failures.append((name, case.source, "expected", case.expected[:160],
                                          "cawk", result[0], result[1][:160], result[2][:120],
                                          "interpreted", interpreted[0], interpreted[1][:160]))
                    continue
                matched += 1
                if not same and not (case.reference_error and other[:2] == (2, b"") and other[2]):
                    self.failures.append((name, "unexpected reference output", other[0],
                                          other[1][:160], other[2][:160]))
            except subprocess.TimeoutExpired:
                self.failures.append((name, "timeout"))
        print(f"One True AWK table expectations: cawk {matched}/{len(cases)}, bawk {reference}/{len(cases)}")

    def expressions(self, start, count):
        def run(source, args, data, binary=self.exe, raw=False):
            flags = ["--interpret"] if raw else []
            status, out, _ = self.call(binary, [*flags, "-safe", *args, source], data, {})
            return status, out

        direct = 0
        remainders = []
        for seed in range(start, start + count):
            self.runs += 1
            source, args, data = awkexpressions.generate(seed)
            try:
                expected = run(source, args, data, self.ref)
                result = run(source, args, data)
                interpreted = run(source, args, data, raw=True)
                if result[0] == expected[0] == 0 and result == interpreted:
                    if expected == result:
                        direct += 1
                        continue
                    if awkexpressions.verify_remainders(seed, run, result[1], expected[1]):
                        remainders.append(seed)
                        continue
                self.failures.append((f"expression seed {seed}", source, args, data[:160],
                                      "reference", expected[0], expected[1][:160],
                                      "optimized", result[0], result[1][:160],
                                      "interpreted", interpreted[0], interpreted[1][:160]))
            except subprocess.TimeoutExpired:
                self.failures.append((f"expression seed {seed}", "timeout"))
        if count:
            print(f"Generated expressions: {direct}/{count} exact reference matches")
            if remainders:
                print(f"Independently verified fmod differences at seeds {remainders}")

    def fuzz(self, start, count):
        for seed in range(start, start + count):
            argv, data, unordered = generated(seed)
            before = len(self.failures)
            self.check(f"seed {seed}", argv, data, unordered=unordered)
            if len(self.failures) != before:
                self.failures[-1] += (repr(argv), "input starts with " + repr(data[:180]))

    def workloads(self):
        path = self.directory / "workloads"
        awkdata.generate(path, rows=1200)
        self.check("public CSV verification", ["-F,", "{ s += $3 } END { print s }", str(path / "awk-orders.csv")])
        for name, argv in awkdata.workloads(path):
            # Include both complete CPU loops under sanitizer instrumentation.
            self.check(name, argv, unordered=name in awkdata.UNORDERED, timeout=180)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bin", type=Path, required=True)
    p.add_argument("--reference", type=Path, required=True)
    p.add_argument("--fuzz", type=int, default=0, metavar="N", help="add N generated programs")
    p.add_argument("--fuzz-start", type=int, default=0, metavar="SEED", help="start the generator at SEED")
    p.add_argument("--expressions", type=int, default=0, metavar="N",
                   help="add N generated expression and language tests")
    p.add_argument("--expression-start", type=int, default=0, metavar="SEED",
                   help="start the expression generator at SEED")
    p.add_argument("--one-true-awk", type=Path, metavar="PATH",
                   help=f"also run programs in the source tree at {ONE_TRUE_AWK}")
    p.add_argument("--one-true-awk-tables", type=Path, metavar="PATH",
                   help=f"also extract seven data tables at {ONE_TRUE_AWK} without running the shell drivers")
    args = p.parse_args()
    try:
        corpus = one_true_awk(args.one_true_awk) if args.one_true_awk else None
        tables = None
        if args.one_true_awk_tables:
            tables = list(awktables.cases(one_true_awk(args.one_true_awk_tables, tables=True)))
    except (OSError, ValueError) as error:
        p.error(str(error))
    if min(args.fuzz, args.fuzz_start, args.expressions, args.expression_start) < 0:
        p.error("generator count and starting seed must be nonnegative")
    exe = args.bin.resolve(strict=True)
    ref = args.reference.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="cawk-") as tmp:
        path = Path(tmp)
        (path / "first").write_text("red 1\nblue 2\n", encoding="ascii")
        (path / "second").write_text("green 3\ngold 4\n", encoding="ascii")
        (path / "pre.awk").write_text('BEGIN{OFS=":"}\n', encoding="ascii")
        (path / "body.awk").write_text("{print $1,$2}\n", encoding="ascii")
        suite = Suite(exe, ref, path)
        suite.fixtures()
        suite.language_edges()
        suite.plan_edges()
        suite.arithmetic()
        suite.streams()
        suite.options()
        suite.diagnostics()
        suite.output_errors()
        suite.workloads()
        suite.independent()
        if corpus is not None:
            suite.upstream(corpus)
        if tables is not None:
            suite.tables(tables)
        suite.fuzz(args.fuzz_start, args.fuzz)
        suite.expressions(args.expression_start, args.expressions)
        for failure in suite.failures:
            print("FAIL", *failure)
        print(f"cawk: {suite.runs - len(suite.failures)}/{suite.runs} cases passed")
        return int(bool(suite.failures))


if __name__ == "__main__":
    raise SystemExit(main())
