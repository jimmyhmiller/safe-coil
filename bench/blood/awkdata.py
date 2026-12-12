"""Deterministic awk inputs and programs for the local head-to-head run.

The first ten workloads reconstruct the operations named at blood-lang.org/bawk.
The site gives categories and sizes. Its complete scripts and input files
were unavailable. The last eight workloads use upstream programs with those
names. All data is generated locally without downloads or dependencies.

The six frawk programs are from https://github.com/ezrosent/frawk/tree/
d548b159a5a76c12de508f8bf415fdc09e609f0a/info/scripts (MIT option).
The loop and Mandelbrot programs are from https://github.com/benhoyt/goawk/tree/
0ab4f2e897e874c43835502f186b387a90721b41/testdata (MIT).

MIT License

Copyright (c) 2020 Eli Rosenthal
Copyright (c) 2022 Ben Hoyt

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import argparse
import itertools
from pathlib import Path

# The two tabulated passes on https://blood-lang.org/bawk give byte
# sizes, but no row counts. These are our synthetic record counts.
LOG_ROWS = 2_000_000
LOG_BYTES = 220 * 2**20
TSV_BYTES = 57 * 2**20
LARGE_BYTES = 1_132_000_000

# POSIX does not prescribe the order of associative array traversal.
UNORDERED = frozenset({"count by key", "word frequency", "groupby"})

# frawk info/scripts/sum2.sh, filter.sh, select.sh, groupby.sh, complex_sum.sh
# and stat_2.sh. Use the sequential TSV variants. complex_sum.sh is the
# original numeric expression and "GS" predicate applied to the same TSV.
SUM2 = r'''{sum1 += $4; sum2 += $5;} END { print sum1,sum2}'''
FILTER = r'''$4 > 0.000024 && $16 > 0.3'''
SELECT = r'''BEGIN { OFS="\t" } { print $1,$8,$19 }'''
GROUPBY = r'''
BEGIN { getline; }
{ N[$6]++; SUM[$6]+=$2; }
END {
    OFS="\t"
    for (k in N) {
        print k, ((SUM[k])/N[k]);
    }
}'''
COMPLEX_SUM = r'''function max(x,y) { return x<y?y:x; } "GS" == $8 { accum += (0.5*$1+0.5*max($4+0,$5+0))/1000.0 } END { print accum; }'''
STAT_2 = r'''function min(x,y) { return x<y?x:y; }
function max(x,y) { return x<y?y:x; }
function step_sum(x) { SUM += x; }
function step_stddev(x, k,  xa2) { xa2 = (x - A) * (x - A); A = A + (x-A)/k; Q=Q+((k-1)/k)*xa2; }
NR==1  { h2 = $5; h1 = $6; }
NR > 1 {
    # f2 is numeric, f1 is a string
    f2=$5+0; f2Len = length($5);
    f1=$6; f1Len = length($6);
    if (NR==2) {
        min1=max1=f1;
        min2=max2=f2;
        min1L=max1L=f1Len;
        min2L=max2L=f2Len;
    } else {
        min1 = min(min1, f1)
        min2 = min(min2, f2)
        min1L = min(min1L, f1Len)
        min2L = min(min2L, f2Len)
        max1 = max(max1, f1)
        max2 = max(max2, f2)
        max1L = max(max1L, f1Len)
        max2L = max(max2L, f2Len)
    }
    step_sum(f2);
    step_stddev(f2, NR-1);
}
END {
    N=NR-1 # account for header
    print "field","sum","min","max","min_length","max_length","mean","stddev"
    print h2,SUM,min2,max2,min2L,max2L,(SUM/N), sqrt(Q/(N-1))
    print h1,"NA",min1,max1,min1L,max1L,"NA","NA"
}'''

# GoAWK testdata/tt.x2_sum_loop and testdata/tt.x1_mandelbrot.
SUM_LOOP = r'''BEGIN {
    for (i=0; i<10000000; i++) {
        sum += i*2
    }
    print sum
}'''
MANDELBROT = r'''# Generate and display the Mandelbrot set

BEGIN {
    # Constants to determine size and coordinates of grid
    if (!width) width = 600
    if (!height) height = 300
    min_x = -2.1; max_x = 0.6
    min_y = -1.2; max_y = 1.2
    iters = 32

    # "Colors", from '.' (diverges fastest) to '@' (diverges slowly),
    # and then ' ' for doesn't diverge within `iters` iterations.
    colors[0] = "."
    colors[1] = "-"
    colors[2] = "+"
    colors[3] = "*"
    colors[4] = "%%"
    colors[5] = "#"
    colors[6] = "$"
    colors[7] = "@"
    colors[8] = " "

    # Loop from top to bottom, and for each line left to right
    inc_y = (max_y-min_y) / height
    inc_x = (max_x-min_x) / width
    y = min_y
    for (row=0; row<height; row++) {
        x = min_x
        for (col=0; col<width; col++) {
            zr = zi = 0
            for (i=0; i<iters; i++) {
                # Main calculation: z = z^2 + c
                old_zr = zr
                zr = zr*zr - zi*zi + x
                zi = 2*old_zr*zi + y
                # Stop when magnitude is greater than 2
                if (zr*zr + zi*zi > 4) break
            }
            # Scale "color" according to how fast it diverged
            printf colors[int(i*8/iters)]
            x += inc_x
        }
        y += inc_y
        printf "\n"
    }
}
'''


def _records():
    """Vary status, hot keys, path lengths and numeric widths independently."""
    services = ("api", "auth", "queue", "billing", "search", "cache", "catalog")
    regions = ("us-east", "eu-west", "us-west", "ap-south")
    routes = ("orders", "accounts", "sessions", "deliveries", "products")
    methods = ("GET", "GET", "POST", "PUT", "GET", "DELETE")
    state = 20261212
    for i in itertools.count():
        state = (1664525 * state + 1013904223) & 0xFFFFFFFF
        service = services[(state >> 13) % len(services)]
        worker = 0 if (state >> 10) % 8 == 0 else state % 37
        level = state >> 24
        if level < 7:
            severity, codes = "ERROR", (500, 502, 503, 504)
        elif level < 31:
            severity, codes = "WARN", (401, 403, 404, 429)
        else:
            severity, codes = "INFO", (200, 200, 200, 206)
        code = codes[(state >> 4) % len(codes)]
        method = methods[(state >> 7) % len(methods)]
        route = routes[(state >> 17) % len(routes)]
        # One permutation per two million requests. The mix fixes the small
        # log's byte count. Its phase also puts a record boundary at 1.132 GB.
        rank = (i * 65537 + 600_000) % LOG_ROWS
        if rank < 800_000:
            client = "mobile"
        elif rank < 1_000_000:
            client = "batch"
        elif rank < 1_269_738:
            client = "cron"
        else:
            client = "web"
        yield (
            f"{service}-{worker:02d} {severity} {(state >> 9) % 2407} "
            f"{i // 3600 % 24:02d}:{i // 60 % 60:02d}:{i % 60:02d} "
            f"{regions[state >> 30]} {method} /api/v1/{route}/{state % 1024} "
            f"status={code} bytes={(state >> 3) % 65536} user={state % 4096} "
            f"shard={i % 23} client={client}\n"
        ).encode("ascii")


def generate(out: Path, rows=LOG_ROWS):
    """Produce a log and a CSV of rows records and a TSV of half as many."""
    if rows < 6:
        raise ValueError("at least 6 rows are needed for the statistics script")
    out.mkdir(parents=True, exist_ok=True)
    with (out / "awk-log.txt").open("wb") as fp:
        fp.writelines(itertools.islice(_records(), rows))
        if rows == LOG_ROWS and fp.tell() != LOG_BYTES:
            raise ValueError(f"expected {LOG_BYTES} log bytes, got {fp.tell()}")
    with (out / "awk-orders.csv").open("w", encoding="ascii", newline="\n") as fp:
        for i in range(rows):
            x = (i * 2654435761 + 314159) & 0xFFFFFFFF
            state = "paid" if (x >> 15) % 4 else "pending"
            fp.write(
                f"{i},account-{x % 5000},{x % 12000}.{x // 12000 % 100:02d},"
                f"warehouse-{x % 29},{state},sku-{x % 2713}\n"
            )
    with (out / "awk-metrics.tsv").open("w", encoding="ascii", newline="\n") as fp:
        # The frawk scripts use two source datasets. Keep the numeric rate
        # and score in columns 4 and 16, a number and a string in 5 and 6,
        # and the GS category in 8. The projection reaches column 19.
        columns = ("id count class rate amount location unit kind zone sensor "
                   "channel quality retries stage fold score state lane label")
        fp.write("\t".join(columns.split()) + "\n")
        locations = "LOTCBF"
        kinds = ("GS", "PA", "RX")
        for i in range(rows // 2):
            x = (i * 22695477 + 1) & 0xFFFFFFFF
            loc = locations[(x >> 12) % len(locations)]
            kind = kinds[(x >> 19) % len(kinds)]
            # A missing quality grade is marked NA for 29,704 measurements
            # per million, bringing the complete TSV including header to 57 MiB.
            rank = (i * 65537) % (LOG_ROWS // 2)
            quality = "NA" if rank < 29_704 else "ABC"[(x >> 6) % 3]
            fp.write(
                f"{i}\t{(x >> 17) % 13}\t{x % 9}\t0.{x % 65:06d}\t"
                f"{x % 997}.{(x >> 3) % 10}\t{loc}{x % 37}\t{x % 7}\t{kind}\t"
                f"{'NEWS'[x % 4]}\t{(x >> 7) % 10}\t{x % 5}\t{quality}\t"
                f"{(x >> 20) % 3}\t{(x >> 11) % 5}\t{i % 6}\t0.{(x >> 8) % 100:02d}\t"
                f"{'ABC'[(x >> 14) % 3]}\t{(x >> 15) % 8}\t{(x >> 31) % 2}\n"
            )
        if rows == LOG_ROWS and fp.tell() != TSV_BYTES:
            raise ValueError(f"expected {TSV_BYTES} TSV bytes, got {fp.tell()}")


def generate_large(out: Path, size=LARGE_BYTES):
    """The published size ends on a full record. Custom sizes may cut one."""
    out.mkdir(parents=True, exist_ok=True)
    with (out / "awk-large.txt").open("wb") as fp:
        left = size
        for record in _records():
            if size == LARGE_BYTES and len(record) > left:
                raise ValueError(f"partial log record at the {LARGE_BYTES}-byte boundary")
            fp.write(record[:left])
            left -= len(record)
            if left <= 0:
                break


def _log_workloads(path):
    return [
        ("sum column", ["{ s += $3 } END { print s }", path]),
        ("print $1", ["{ print $1 }", path]),
        ("count by key", ["{ n[$1]++ } END { for (k in n) print k, n[k] }", path]),
        ("regex filter", ["/status=[45][0-9][0-9]/", path]),
        ("literal filter", ["/INFO/", path]),
        ("field projection", ["{ print $1, $3, $7 }", path]),
        ("formatted printf", [r'{ printf "%-12s %s %05d\n", $1, $2, $3 }', path]),
        ("word frequency", [
            "{ for (i=1; i<=NF; i++) w[$i]++ } END { for (k in w) print k, w[k] }",
            path,
        ]),
        ("global substitution", ['{ gsub(/INFO/,"NOTICE"); print }', path]),
    ]


def workloads(out: Path) -> list[tuple[str, list[str]]]:
    """Programs and arguments, excluding the executable, in chart order."""
    csv = str(out / "awk-orders.csv")
    tsv = str(out / "awk-metrics.tsv")
    return [
        *_log_workloads(str(out / "awk-log.txt")),
        ("CSV sum and filter", ["-F,", '$5 == "paid" { s += $3 } END { print s }', csv]),
        ("sum2", ["-F", r"\t", SUM2, tsv]),
        ("published filter", ["-F", r"\t", FILTER, tsv]),
        ("published select", ["-F", r"\t", SELECT, tsv]),
        ("groupby", ["-F", r"\t", GROUPBY, tsv]),
        ("complex_sum", ["-F", r"\t", COMPLEX_SUM, tsv]),
        ("stat_2", ["-F", r"\t", STAT_2, tsv]),
        ("sum_loop", [SUM_LOOP]),
        ("mandelbrot", [MANDELBROT]),
    ]


def large_workloads(out: Path) -> list[tuple[str, list[str]]]:
    return _log_workloads(str(out / "awk-large.txt"))[:5]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("out", type=Path)
    cli.add_argument("--rows", type=int, default=LOG_ROWS)
    cli.add_argument("--large", action="store_true", help="generate only the 1.132 GB log")
    args = cli.parse_args()
    if args.large:
        generate_large(args.out)
    else:
        generate(args.out, args.rows)
