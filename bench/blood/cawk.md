# cawk

`cawk` runs AWK programs on files or standard input. A file operand of `-`
reads standard input. With no data files, the first input record comes from
standard input. Assignments among the file operands take effect as the input
cursor reaches them. Use `-v` for settings needed by `BEGIN`.

## Build and verify

From `bench/blood` on Apple Silicon, with the installed Coil toolchain and
the shared I/O dependencies, run

```sh
python3 -B build.py awk
python3 -B tests/cawk.py --bin ../../build/blood/release/cawk --reference /path/to/bawk
```

The same code builds with `--use safe.check`. The stricter `race.checked`
checker confines access to platform primitives to shared libraries. The
parser, evaluator, optimizers, formatters and regular expression engine run
inside the checked Coil program. The executable needs no external AWK.

Try these examples from the same directory.

```sh
cawk=../../build/blood/release/cawk
printf 'a 3\nb 2\na 1\n' | "$cawk" '{ n[$1]+=$2 } END { for (k in n) print k,n[k] }'
printf 'red,4\nblue,12\n' | "$cawk" -F, -v min=10 '$2>=min { print $1 }'
"$cawk" -f totals.awk orders.csv
"$cawk" --interpret 'NR==1 || /failed/' events.log
```

## Behavior

- Supply program text as an argument, or use one or more `-f file` options.
  `-f -` reads program text from standard input. `--` ends option parsing.
- Use `-F fs` for the initial field separator. Whitespace, single-character,
  empty and extended regular expression separators work. `RS=""` selects
  blank-line paragraph mode. `RS` may also be a regular expression.
- Rules support `BEGIN`, `END`, ranges, omitted patterns or actions,
  conditionals, loops, `next`, `nextfile`, `exit`, recursive functions and
  local parameters. Scalars pass by value and arrays by reference. Array
  keys can use multiple subscripts. Traversal order is unspecified.
  As in bawk, plain assignment evaluates a computed destination before
  the right-hand side. Compound assignment evaluates its operand first.
  For portable programs, avoid modifying the same index on both sides.
- Scalars distinguish uninitialized values, text, numbers and numeric input
  strings. Assignment to fields or `NF` rebuilds the record with `OFS`.
  The input cursor counts records in 64 bits and rounds to binary64 when
  exposing `NR` or `FNR`. Values outside the signed 64-bit range retain
  their floating-point magnitude. The implementation uses binary64
  arithmetic, `OFMT`, `CONVFMT`, `printf` and `sprintf`. It supports AWK math
  and string functions, `match`, `split`, `sub`, `gsub`, `RSTART` and `RLENGTH`.
- `getline` can read the input sequence, a named file or command output.
  Output supports `>`, `>>`, pipes, `close` and `fflush`. The output names
  `-` and `/dev/stdout` share the standard output buffer. When one name
  identifies both a writer and a reader, `close` closes the writer first.
  A program can explicitly run a command with `system` or a pipe.
- `-safe` and `--safe` reject redirection, pipes and `system` and prevent
  edits to `ARGV` from opening new paths. Supply code inline or via `-f -`.
  They allow the original data files, stdin, stdout, stderr and access to
  `ENVIRON`. These flags impose no CPU or memory quota. Use a separate
  sandbox for untrusted programs.
- `--posix` or `POSIXLY_CORRECT` disables the `-Ft` tab shorthand, the
  `**` exponent alias and traditional replacement escape handling.
  Character indexing and case conversion use UTF-8 by default. `LC_ALL`,
  `LC_CTYPE` and `LANG` select byte semantics for `C` or `POSIX`.
- The default exit status is zero. An explicit `exit` can supply a status.
  Syntax, input, runtime and output errors produce a diagnostic and status
  2, including when a pipe reader closes early. Diagnostics identify source
  lines relative to each `-f` file. Runtime errors during record processing
  also show the current `FILENAME` and positive integer `FNR` when available.
  `-h` or `--help` prints usage and `-V` or `--version` prints the version.

## Execution

`awkparse` tokenizes the source, parses expressions and statements, resolves
forward function calls and infers array parameters. `awkeval` evaluates the
resulting syntax tree. It keeps the record, fields, variables, regular
expressions and open streams in a per-invocation machine. Each input stream
has its own read-ahead buffer. Long records can span reads. For regex
record separators, `awkrs` retains active match positions across short reads
until no earlier or longer separator can still match.

For suitable newline-delimited programs, `awkplan` and `awkrows` compile
record expressions into operations on byte ranges and numeric registers.
They support filters, field projection, formatting, reductions, associative
counts and sums, and scalar arithmetic including simple inlined functions.
`awkscan` searches for record endings with pairs of SIMD vectors.
It locates fields on demand using checked byte masks for whitespace.
For nearby fields it tries a 32-byte prefix before scanning farther.
Single-column sums keep the accumulator in a register. `awkgroup` stores
short string keys inline. At a buffer boundary, remaining live values are
copied out before the next read. `awknumeric`
also compiles suitable numeric loops to a small instruction set. Its
integer induction optimization handles ascending or descending strides
with inclusive or exclusive bounds. It requires a proof that every
intermediate sum and product fits exactly in binary64. Other forms use
the ordinary evaluator.
`--interpret` disables the record and loop optimizations for cross-checking.

## Validation and workloads

`tests/cawk.py` generates fixtures in a temporary directory and compares
stdout and exit status to `bawk` 0.1.1. Error cases check for diagnostics.
The tests include both execution modes on all 18 benchmark programs.
Only tests whose output order comes from associative array iteration sort
their entries, retaining duplicates.

The measured release build passed 23,499 checks, including the two pinned
upstream sets and both generators below. Separate builds using
AddressSanitizer, UndefinedBehaviorSanitizer and ThreadSanitizer each
passed 1,499 checks with both upstream sets.
All three instrumented builds also matched all 23 full benchmark outputs.

### Larger checks

The optional test flags work independently. To run them all, supply a local
checkout of [One True AWK at revision 72e9b56](https://github.com/onetrueawk/awk/tree/72e9b56caddb4a6f8d1405315a5183c26b8650a4)
or its `testdir` directory.

```sh
python3 -B tests/cawk.py --bin ../../build/blood/release/cawk --reference /path/to/bawk \
    --one-true-awk /path/to/awk --one-true-awk-tables /path/to/awk \
    --fuzz 10000 --expressions 12000
```

- `--one-true-awk PATH` verifies a pinned SHA-256 over the 246 program
  files and two inputs before running anything. It reads only these local
  fixtures. Each invocation has a fresh temporary directory and a fixed
  environment. The tests compare status, stdout and all files after each
  run. The 58 `p.*` programs receive `test.countries` twice and the 167
  `t.*` programs receive `test.data`. The 21 `tt.*` programs get 120
  synthetic log records. One script, `t.match1`, has its `/dev/tty`
  redirection changed to a relative file so the runner can compare it.
  Most programs run in `-safe` mode. The reviewed exceptions use relative
  output files or feed fixture data to `sort` or `cat`. The runner checks
  that the command in `p.49` is unreachable on the supplied input.
- `--one-true-awk-tables PATH` separately verifies the SHA-256 of seven
  files from that revision. `tests/awktables.py` extracts 922 probes from
  `T.re`, `T.utfre`, `T.sub`, `T.utf8bad`, `T.expr`, `T.utf` and `T.int-expr`.
  It never invokes their shell drivers. It supplies each input directly
  and checks both cawk modes and the reference against the upstream
  expectations. All three invocations use `-safe`.
- `--fuzz 10000` generates 10,000 programs with synthetic data. Use
  `--fuzz-start N --fuzz 1` to rerun one seed.
- `--expressions 12000` cycles through 24 expression, control flow,
  formatting, array and record-processing families at seeds 0 through
  11,999. `tests/awkexpressions.py` gives each seed its own random stream
  initialized with `seed + 195791`. Use `--expression-start N --expressions 1`
  to reproduce one program. Both cawk modes must agree for every seed.

### Reference differences

The test suite also checks bounded ERE alternation against an independent
expected result. For `match("aabbbbaa", /(a|b){1,3}/)`, the correct
leftmost-longest match has length 3. The reference returned 8 in local
testing. The analogous `[ab]{1,3}` matched three characters in both tools.
A second independent check covers large floating-point remainders.
The [POSIX AWK specification](https://www.man7.org/linux/man-pages/man1/awk.1p.html)
defines `%` in terms of `fmod`. For example, `1e18 % 7` yields 1 in `cawk`.
The reference yielded 0. In the 12,000-program run, seeds 4440, 7872,
7944 and 9336 exhibited this difference. The runner separately reports
exact reference matches and verified remainder differences. For the latter,
it requires the entire reference output to be reproduced by expanding
remainders using a rounded quotient. It also traces all executed remainders,
checks each result against Python's `math.fmod` and verifies that removing
the trace leaves the original cawk output. Other differences fail the run.

The record counter tests also supply an independent expectation when
`NR` or `FNR` exceeds signed 64-bit range. For example, `NR=1e20`
remains positive after reading a record, as it does in macOS AWK.
On this input, `bawk` either wrapped or trapped depending on the rule.

When a numeric value is assigned to a field, `print $1` uses `OFMT`
and a later `printf` still sees the original number. For example,
setting `OFMT="%.2f"` and `CONVFMT="%.4f"` before `$1=1.234567`
makes `print $1` produce `1.23`, as in macOS AWK. The reference printed
`1.2346` in that case. Reconstructing `$0` uses `CONVFMT` in cawk.

The optional tables include seven cases where `bawk` 0.1.1 reports
status 2. Six involve the `j` length modifier in `printf`, for example
`printf "%jd\n", 7`. One treats an unmatched right parenthesis as a
literal character in the ERE `/...)/`. The tables require both cawk modes
to match the supplied output in all seven cases, as macOS AWK does.

For output to a closed pipe, cawk reports status 2 where the reference
can terminate with `SIGPIPE`.

Commands launched from `BEGIN` inherit standard input. In particular,
`BEGIN { system("cat") }` can consume the input before the first record,
as in macOS AWK. The reference left that input for the AWK record loop
in local pipe tests.

### Benchmark inputs

Generate the two-million-row log, comma-separated orders and one-million-row
TSV first. The second command creates a separate 1,132,000,000-byte log.
With the pinned reference binary installed in the shared reference directory,
the final command checks all 23 outputs without timing them.

```sh
python3 -B awkdata.py ../../build/blood/corpus
python3 -B awkdata.py ../../build/blood/corpus --large
python3 -B run.py --tools awk --verify-only
```

The local corpora reproduce the workload categories on
[the bawk page](https://blood-lang.org/bawk). The original input files and
full benchmark commands were unavailable. `awkdata.py` contains the actual
argument lists, including reconstructed log and CSV operations, six TSV
programs based on [frawk scripts](https://github.com/ezrosent/frawk/tree/d548b159a5a76c12de508f8bf415fdc09e609f0a/info/scripts)
and two [GoAWK CPU programs](https://github.com/benhoyt/goawk/tree/0ab4f2e897e874c43835502f186b387a90721b41/testdata),
with source revisions and license notices.

See the [comparison tables and raw samples](results/README.md) for the Blood
medians and paired wins, and for upstream output comparisons.

## Limits

This is a single-threaded AWK implementation. It has no self-updater, quoted
CSV mode or GNU-specific features such as `FPAT`, `RT`, `gensub`, `asort`
or `BEGINFILE`. `-F,` treats commas inside quotes as separators too. Numeric
input and output use a decimal point. It does not implement language-specific
collation or multi-character case mappings. The checked SIMD fast paths
target little-endian platforms.

Field indices, format width and precision are limited to 1,048,576. The
parser bounds nesting at 200 and a single operator chain at 500. Evaluation
bounds expression depth at 384 and function call depth at 128. The shared
regex engine also imposes expression and execution limits. Memory use scales
with live records, open streams, active values and distinct array keys.
