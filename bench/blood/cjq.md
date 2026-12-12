# cjq

`cjq` runs a jq filter over a sequence of JSON values. It reads standard
input when no files are given or a filename is `-`. A value can span lines,
and a line can contain several values. The default filter is `.`.

## Build and verify

Run these commands from `bench/blood` on Apple Silicon with Coil installed.
The package uses the shared platform and compression dependencies even
when building just this command.

```sh
python3 -B build.py jq
bin=../../build/blood/release/cjq
python3 -B tests/cjq.py --bin "$bin" --reference /path/to/bjq
```

The command, parser, filter compiler, interpreter, decimal conversion, time
zone reader and shared regex engine use checked Coil. `race.checked` applies
the `safe.check` rules and restricts unsafe code to the safety library and
shared platform interfaces. Queries and JSON are processed in the executable.

The local suite uses Python's standard library. It compares exact stdout,
exit status and the presence of diagnostics with `bjq` 0.1.1 on generated
records and filters. Independent checks cover randomized JSON trees, updates,
path enumeration, event streams, dates, modules, recursion limits and early
cancellation of large generators. Pipe tests check that results arrive while
the producer still has stdin open.

To compare with the [jq 1.8.2 test fixtures](https://github.com/jqlang/jq/tree/jq-1.8.2/tests),
use an existing trusted copy of the jq source tree. This report has no
network dependency. It exits nonzero if any fixture differs.

```sh
python3 -B tests/jq_upstream.py --bin "$bin" --test-dir /path/to/jq/tests --failures
```

The report invokes `cjq` on all seven `*.test` files, including the module,
regular expression and optional fixtures. It passes the fixture library
directory using `-L`. The CLI comparison matched **816 of 879** fixtures.
It requires each normal case to exit zero and produce the expected sequence
of JSON values. For expected compilation failures it checks exit 3, empty
stdout and a diagnostic. Caught errors are output values, so wording matters
there. The comparison differs from jq's internal C test harness, which can
accept a runtime error after the expected results.

The 63 differences include 47 output differences and 16 nonzero exits.
Examples include the wording of caught errors, binary64 negation of large
numbers and acceptance of surrounding whitespace by `tonumber`. Nonzero
exits include bare `NaN` in input, deep constructions and uncaught filter
errors. See the [comparison with jq, jaq and bjq](upstream_jq.md#compatibility-with-jq-182)
for the breakdown by file. These checks are separate from the timings.

## Examples

```sh
bin=../../build/blood/release/cjq
printf '%s\n' '{"id":1,"ok":false}' '{"id":2,"ok":true}' | "$bin" 'select(.ok) | .id'
"$bin" -r '.user.name' access.ndjson
"$bin" -c 'select(.status >= 400) | {id: .user.id, path, ms}' access.ndjson
"$bin" -c '.ms |= . + 1' access.ndjson
"$bin" -sc 'group_by(.status) | map({status: .[0].status, count: length})' access.ndjson
"$bin" -n --arg name 'Jo' --argjson ids '[3,7]' '{name:$name, ids:$ids}'
printf '%s\n' 'a=7' 'b=8' | "$bin" -Rc 'capture("(?<key>.+)=(?<value>[0-9]+)")'
printf '%s\n' '{"x":[1,2]}' | "$bin" --stream -c '.'
printf '%s\n' '1' '2' '3' | "$bin" -n 'reduce inputs as $n (0; .+$n)'
```

## Command line

Use `--help` for long option names. The default is monochrome JSON with
two spaces per level.

* `-c` selects compact JSON, `-S` sorts keys and `-a` escapes non-ASCII
  characters in JSON. `--tab` uses tabs and `--indent N` uses 0–7 spaces.
  `-C` requests ANSI color. `-M` disables color.
* `-r` writes strings without quotes, `-j` joins raw results without newlines
  and `--raw-output0` terminates each result with NUL. The latter rejects
  strings containing NUL.
* `-n` supplies one null input. `-R` reads lines as strings. `-s` slurps
  JSON values into an array, or all raw bytes into one string with `-R`.
  `--unbuffered` flushes each result.
* `--stream` yields `[path,value]` for scalars and empty containers and
  `[path]` for closing nonempty containers. `--stream-errors` also reports
  bad input as `[message,path]`. `--seq` handles JSON text sequences delimited
  by the ASCII record separator and resumes at the next separator on error.
* `-f` reads a filter from a file. Use `--arg`, `--argjson`, `--rawfile` or
  `--slurpfile` for named values. `--args` and `--jsonargs` populate
  `$ARGS.positional`. Use `--` to end option processing.
* `-e` returns 1 for a last result of false or null and 4 for no results.
  Option and file errors use 2, compilation errors 3 and JSON or evaluation
  errors 5. A later input can still produce results after a filter error.

## Filters

Field access includes quoted names, computed subscripts, negative indices,
slices, iteration, recursive descent and optional steps. Filters support
pipes, commas, array and object constructors, string interpolation,
`if` and `elif`, `try` and `catch`, arithmetic, comparisons, Boolean operators
and `//`. Define filters with `def`, bind variables with `as` and accumulate
values with `reduce` or `foreach`. Array and object destructuring support
alternatives with `?//`. `label` and `break` provide early exit.

Assignment and update support fields, indices, slices, iteration and
selected paths. Use `del`, `path`, `paths`, `pick`, `getpath`, `setpath` and
`delpaths` to work with nested data. `tostream`, `truncate_stream` and
`fromstream` convert and transform stream events.

Common builtins include `map`, `map_values`, `select`, `empty`, `length`,
`utf8bytelength`, `keys`, `keys_unsorted`, `values`, `type`, `has`, `in`,
`contains`, `inside`, `range`, `limit`, `skip`, `first`, `last`, `nth`,
`reverse`, `sort`, `unique`, `min`, `max`, `add`, `group_by`, `sort_by`,
`unique_by`, `min_by`, `max_by`, `transpose`, `combinations`, `to_entries`,
`from_entries`, `with_entries`, `walk`, `INDEX`, `JOIN` and `IN`. Run
`"$bin" -n 'builtins'` for the list of names and arities.

String operations include `split`, `join`, `startswith`, `endswith`, `indices`,
`explode`, `implode`, ASCII case conversion, `tostring`, `tonumber`, `tojson`
and `fromjson`. Formats include `@csv`, `@tsv`, `@json`, `@text`, `@base64`,
`@base64d`, `@uri`, `@urid`, `@html` and `@sh`. Regex filters include `test`,
`match`, `capture`, `sub`, `gsub`, `scan` and `splits`. Match offsets count
Unicode scalars. The `l` flag requests leftmost-longest matching.

Filters can read additional values with `input` and `inputs` and inspect
`input_filename` and `input_line_number`. `debug` and `stderr` write diagnostics.
`halt` and `halt_error` stop processing. `env` and `$ENV` expose the process
environment. Only run trusted filters and modules.

### Dates

`fromdateiso8601` and `todateiso8601` use whole seconds and four-digit years
in UTC. `now` returns Unix seconds. `gmtime`, `localtime` and `mktime` use
eight-element calendar arrays with zero-based months and day-of-year.
`strftime`, `strflocaltime` and `strptime` support common numeric, English
month and weekday, week-number, time and offset formats. These include
`%F`, `%T`, `%s`, `%G-W%V-%u` and `%z`. `%Z` parses UTC and GMT only.

Local conversions read the system time zone or an explicit `TZ` such as
`America/New_York`. The reader understands [TZif transition tables](https://www.rfc-editor.org/rfc/rfc9636.html)
and POSIX daylight saving rules with explicit transition dates. It does
not use locale-specific names or process leap-second tables.

### Modules

Add directories with `-L DIR` or `-LDIR`. For example, given a file
`lib/amount.jq` containing `def twice: . * 2;`, run the following.

```sh
"$bin" -n -L lib 'import "amount" as a; 12 | a::twice'
"$bin" -n -L lib 'include "amount"; 12 | twice'
"$bin" -n -L lib '"amount" | modulemeta'
```

`import "data" as $rows;` reads `data.json` as an array of JSON values,
available through `$rows` and `$rows::rows`. The loader also looks for a
same-named file in a subdirectory, such as `lib/amount/amount.jq`. It
supports literal object metadata and relative `search` paths. Function
overloads keep their own lexical bindings. Cycles are rejected.

Only directories supplied by `-L` are searched. There is no implicit home
library, startup file, native module or executable expansion. Search
paths are checked for absolute names and parent traversal above the given
root. Directory contents and symbolic links are trusted. `modulemeta`
resolves dependencies when reading a module.

## Execution and limits

The compiler resolves variables and filter arguments once. The interpreter
passes results to the next operation as they are produced. Operations such
as array construction and sorting retain values. Objects keep insertion
order, with the last value of a repeated key at its original position.
The parser reuses document storage between input values.

The planner learns literal spans and scalar positions from a parsed
record. Later records must pass key, punctuation, scalar and UTF-8 checks
before producing output. For objects arriving in different orders, a
checked lookup table can match up to 64 members and detect repeated keys.
A mismatch restarts the ordinary parser at the same input position.
Projections, predicates and output fragments come from the parsed filter.

Counting a slurped stream needs only a counter. Constant indexing through
reversals can retain just the selected record or a bounded ring. Compact
arrays emitted in original or reverse order retain batches of rendered
values and offsets. General slurps materialize the array. Memory for a
regular stream depends on the longest line, the largest input value and
the filter's intermediate results. The `--stream` reader stores the active
path, a block of bytes and the current scalar. A filter that collects
events or rebuilds a document can still consume memory proportional to
the result.

* JSON input must be valid UTF-8 with standard number syntax and paired
  surrogate escapes. Raw input replaces invalid subsequences with U+FFFD.
  Literal decimals retain their precision. Arithmetic and unary negation
  use binary64.
* Input nesting is limited to 128 containers. Filters allow 64 levels of
  nested expressions and 512 constructors. Module imports allow 64 levels.
  Recursive evaluation is bounded at 768 active calls and generated values
  at 1,024 container levels. Assignment paths and recursive walks allow
  512 steps. `getpath` accepts up to 10,000 keys. Sparse updates can add
  up to 4,194,304 gap elements and combinations up to one million columns.
* This is a subset of jq. Complex assignment paths, regex behavior, numeric
  conversions, malformed sequence recovery and error messages can differ.
  A generator may emit earlier results before a later error aborts the
  current input. In some expressions bjq discards those intermediate
  results. The shared regex engine supports some extensions bjq rejects,
  such as lookaround and backreferences. There is no self-update command.
