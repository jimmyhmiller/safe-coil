# cgrep

`cgrep` searches files or piped input one record at a time. With a directory
argument it searches recursively and prefixes matches with their paths.
Without a path it reads piped input or searches the working directory. Pass
`-` to select standard input explicitly.

## Build and verify

Run these commands from `bench/blood` with the installed Coil toolchain on
Apple Silicon. The shared I/O layer uses pkg-config for zlib, libzstd,
bzip2, liblzma and liblz4. The test suite and corpus generator use Python
3.14 or later for `compression.zstd`. The reference program also needs
the bzip2, xz and lz4 commands on PATH for the compression tests.

```sh
mkdir -p ../../build/blood
coil build src/cgrep.coil --release --use race.checked -o ../../build/blood/cgrep
python3 -B tests/cgrep.py --bin ../../build/blood/cgrep --reference /path/to/bgrep
```

For the benchmark, run `python3 -B build.py grep`. The helper checks the
source with `safe.check`, builds `../../build/blood/release/cgrep` with the
package's `race.checked` policy and prefers local static archives for the
Homebrew codecs. Pass `--dynamic` to use the dynamic libraries. For
instrumented builds use `python3 -B build.py grep --sanitize address`,
`--sanitize undefined` or `--sanitize thread`. Run the tests with the
corresponding binary under `../../build/blood/address`,
`../../build/blood/undefined` or `../../build/blood/thread`.
The test harness passes sanitizer options through to child processes.

The same sources build with `--use safe.check`. The stricter `race.checked`
checker restricts unsafe code to the shared platform and safety libraries.
The searcher, command-line parser, output formatters and regex engine use
checked Coil. The executable runs the search itself, including `-P`. It does
not launch another search program or link a regex engine.

The tests generate temporary data, compare exit codes and stdout against
`bgrep` 0.1.7 and check whether a diagnostic was emitted. They also pin
expected answers for core operations. Parallel traversals compare whole
records with duplicates preserved. Sorted traversals compare exact bytes.
JSON checks ignore only measured durations. The release passed 1,187
comparisons with `bgrep` and the optional 766 Unicode 17 grapheme tests.
The same 1,953 cases and all 15 workload output checks passed on the
dynamic release and separate AddressSanitizer, UndefinedBehaviorSanitizer
and ThreadSanitizer builds. An extra sweep of 192 combinations checked
component order, explicit roots, repeated inputs and timestamp ties.

## Examples

```sh
bin=../../build/blood/cgrep
"$bin" -n -g '*.coil' 'defn [a-z-]+' src
"$bin" -l -F 'foo.bar' docs
"$bin" --sort path -C2 'error|warning' logs
"$bin" --files -tpy .
"$bin" -P -o '(?<=id=)[0-9]+' requests.log
"$bin" --count-matches -P '(\w+)\s+\1\b' notes.txt
"$bin" -z -c 'timeout' logs.zst
printf 'id=12\nid=48\n' | "$bin" -r 'value=$1' 'id=([0-9]+)'
```

Use `--help` for options and `--type-list` for the built-in filename
patterns. A match normally exits 0, no match exits 1, and a parse or file
error exits 2. A successful quiet search exits 0 even if an earlier file
had an error. Counts are by matching record unless `--count-matches` or
`-co` requests individual spans. `-v` selects nonmatching records.
Line and column numbers start at 1. Byte offsets start at 0.

* Repeat `-e` or use `-f` to combine patterns. `-F` quotes metacharacters.
  `-w`, `-x`, `-i` and `-S` control boundaries and case. Smart case
  inspects decoded literals, ranges and uppercase classes in the default
  dialect. Capital letters in comments and group names do not disable
  folding. With `-P`, unescaped capital letters in the pattern do so.
* `--engine=auto` and `--auto-hybrid-regex` choose the extended parser for
  lookaround, braced Unicode property escapes and unsupported default
  syntax. For example, `-P` gives `a++` possessive behavior while ordinary
  matching treats it as a repeated quantifier. `-P` also accepts branch-reset
  groups, numbered and named backreferences, `\K` and `\X`.
* `-U` permits a match to cross line breaks. Add `--multiline-dotall` to
  include newlines in dot matches. `--null-data` selects NUL-delimited
  records. With `--null-data` even a multiline match stays within one
  NUL-delimited record. `-0` separates filenames with NUL independently.
* Walks honor ignore rules. Positive globs override file exclusions.
  `--hidden`, `--no-ignore`, `-g`, `-t`, `-T`, `--ignore-file`,
  `--type-add`, `--max-filesize`, `--max-depth` and `--follow` refine
  the walk. An explicitly named file bypasses walk filters. A broken
  symlink or a directory cycle found with `-L` reports an error and
  leaves other files searchable. Use `--no-messages` to hide diagnostics.
* `--sort path` visits each root in command-line order and sorts by
  filename within each directory. `--sort modified`, `accessed` or
  `created` compares times across all roots and breaks ties by full
  path. Use `--sortr` for descending order.
* `--json`, `--vimgrep`, `-o`, `-r`, context, offsets, headings, color
  and statistics use the same matched spans. Replacements support numbered
  and named captures, `$0` and `$$`. Output is written to stdout. Input
  files are never edited. Path separators accept one ASCII byte or the
  escapes `\n`, `\r`, `\t`, `\0`, `\\` and `\xHH`. Other separators
  are copied verbatim.
* On a terminal, files use numbered lines and headings by default. A
  pipeline searched on its own keeps unnumbered output unless you pass
  `-n`, `--column`, `--vimgrep` or `--pretty`. Automatic coloring needs
  a terminal with `TERM` set to a value other than `dumb`. Set `NO_COLOR`
  or `CLICOLOR=0` to disable automatic coloring.
* Automatic mode recognizes UTF-8 and UTF-16 byte order marks. An explicit
  `-E utf-8` replaces malformed sequences with U+FFFD. Automatic and raw
  modes preserve invalid bytes in narrow input. The Latin-1 and ASCII
  labels use Windows-1252, including its printable C1 assignments. A
  UTF-16 byte order mark overrides any label except `none`. Use `-a`
  to treat binary input as text.
* Set `CGREP_CONFIG_PATH` to a file with one argument per line. The parser
  also recognizes `BGREP_CONFIG_PATH` and `RIPGREP_CONFIG_PATH` in that
  order. Command-line arguments follow configuration arguments.
  `--no-config` bypasses all three.

## How searches run

An unsorted single-directory search visits entries directly while the
walker owns their directory and path. Workers open regular files relative
to that live directory. Each worker reuses the query, input buffer, capture
storage and output buffer across files. A regular file's known size allows
a read with one extra byte to detect growth. A short read falls back to
streaming complete records. Sorted output uses a publication cursor so
later workers cannot print ahead of an earlier file. The default streaming
walk uses up to seven workers to list files and up to eight to search them.
Explicit thread counts are bounded at 128.

Exact literals use a packed pair of bytes as a SIMD filter and verify all
remaining bytes. The shared `race.bytebits` module packs candidate masks
from four 16-byte comparisons together. Large sets of byte-exact alternatives
use an Aho-Corasick automaton shared across workers. It preserves branch
priority when matching alternatives overlap. When the alphabet-compressed
transition table would exceed 16 MiB, it uses sparse edges and failure
links. For other patterns the compiler can prove that a literal is necessary
for a match, allowing the scanner to skip records without it. The compiler
can also prove that some instruction sequences are equivalent to class runs or
repeated captures around a separator. Those plans answer existence queries
without constructing capture lists. A pair of nibble lookups classifies
64 ASCII bytes at a time. Overlapping windows cover runs that cross a
block boundary. For a repeated word followed by a word boundary, bitmaps
identify candidate gaps and the engine compares the complete second
word with the suffix of the first. The scalar matcher also considers
Unicode characters that can belong to both the word and gap classes.
When a backreference has many possible lengths at one separator, long
near-matches switch to a Knuth-Morris-Pratt prefix table.
Span and replacement queries use the ordinary matchers. No plan depends
on a particular benchmark expression.

The shared `race.regex` module compiles runtime patterns into a Thompson
instruction graph. Its ordered fronts track candidates and captures.
For straight-line programs the engine checks instructions directly. A
mandatory fixed suffix ending at a strict end anchor can be checked once
in reverse, even when earlier instructions have branches.
`compile-posix` selects leftmost-longest matches for AWK. The extended
interpreter adds a heap stack, capture undo log and a work limit for
lookaround, numbered and named backreferences and atomic groups. It also
supports lazy and possessive repetition. `search!` receives a start cursor
separate from the subject bounds, so repeated searches preserve anchors.
All reported spans are half-open byte offsets into the original string.
The text dialect used by `cjq` keeps captures on UTF-8 scalar boundaries
when `(?-u:...)` selects ASCII character classes. The grep dialect
allows byte matching.

## Coverage and limits

* `-P` and `--engine=pcre2` select the extended Coil interpreter. It
  supports common PCRE syntax but does not implement the full PCRE2
  language. Recursive subroutines, conditional groups, callouts and control
  verbs are outside its grammar. Pathological backtracking can exhaust
  its budget and produce a diagnostic. The parser allows 96 levels of
  nesting. Bounded repeats can specify up to 131,071 iterations, or 65,535
  with `-P`. The compiled program must fit in 131,072 instructions.
  Lookbehind in `-P` must have a finite width of at most 256 scalars.
  A fixed-width lookbehind tests one start position. A variable-width
  lookbehind considers only the bounded suffix before the cursor.
  To limit memory use, each Thompson frontier can hold up to 4,194,304
  capture offsets. The extended interpreter permits up to 2,000,000
  backtracking frames and 2,000,000 undo entries. Large fixed-pattern
  files compile directly to the dictionary without a Thompson program.
* Input normally streams in complete records. A single record can grow
  beyond the nominal chunk size. Multiline, before-context, NUL-delimited,
  compressed and transcoded inputs are buffered in memory per active file.
* `-z` decodes gzip, bzip2, XZ, LZ4 frames and Zstandard streams, including
  concatenated members. Header bytes take priority over file extensions.
  Uncompressed input is accepted. The shared compression adapter checks
  window bounds and decoder progress and releases each native context.
  XZ permits up to 1 GiB of decoder working memory. A damaged stream can
  report a decoded prefix and still exit 2. `--mmap` and `--no-mmap` are
  accepted for CLI compatibility.
* The CLI does not self-update. With color enabled, `--hyperlink-format=default`
  emits OSC 8 file links using the displayed paths. Like `bgrep`, the `file`,
  `kitty`, `vscode`, `vscode-insiders` and `file://...` spellings select the
  same format. Use `none` to turn links off. Error text, output ordering
  without `--sort`, elapsed times and some combinations of binary,
  multiline and presentation flags can differ. With `-q`, a worker can
  finish before another thread encounters a broken link. Whether an
  error is diagnosed before the early exit can therefore differ.
* Character properties use Unicode 17.0.0. Classifications can differ from
  tools with older Unicode tables, especially for recently assigned code
  points. The engine uses simple folding and does not normalize text.
  In byte mode, `--no-unicode '\B'` can match between bytes of a
  multibyte character where `bgrep` skips the whole character after
  a word.

## Benchmark inputs

`grepdata.py` builds a reproducible synthetic source tree with 2,530 files,
a 45,600,000-byte concatenated input and 40 Zstandard shards. These are
substitutes for the unavailable compiler checkout and large file used in
the [published bgrep comparison](https://blood-lang.org/bgrep.md).
The 15 commands in `workloads()` follow the published workload types.
The precise expressions for unnamed workloads are our choices. All tools
receive the same input paths and arguments. The corpus is generated before
either executable runs. The harness compares exit status and complete
stdout before timing, sorting directory output as whole lines with
duplicates preserved. This checked 67,443,439 output bytes per executable
on the generated tree. The harness drains a pipe and checks the status and byte
count on every timed run.

To run just the grep workloads with the pinned release binaries, use

```sh
python3 -B reference.py
python3 -B corpora.py ../../build/blood/corpus grep
python3 -B build.py grep
python3 -B run.py --tools grep --rounds 20 --warmups 2
```

See the [comparison tables and raw samples](results/README.md) for the Blood
medians and paired wins, and for upstream output comparisons.

## Unicode data

The generator reads the
[Unicode 17.0.0 Character Database](https://www.unicode.org/Public/17.0.0/ucd/)
and verifies SHA-256 for each file. `coil.unicode` supplies general
categories and case conversion. The additional script, Script_Extensions,
binary property and grapheme break tables are stored in `src/regexdata.coil`.
The matcher decodes only the requested interval lists. Normal builds and
tests require no download.

In `-P` mode `\X` consumes an extended grapheme cluster according to
[UAX #29 revision 47](https://www.unicode.org/reports/tr29/tr29-47.html#Grapheme_Cluster_Boundary_Rules).
This differs from `bgrep` 0.1.7 for some Indic conjuncts and an emoji
sequence. To check all 766 cases independently, append
`--grapheme-tests /path/to/ucd/auxiliary/GraphemeBreakTest.txt` to the
test command using the [Unicode 17 test file](https://www.unicode.org/Public/17.0.0/ucd/auxiliary/GraphemeBreakTest.txt).

```sh
python3 -B regexdata.py --ucd /path/to/ucd --check
python3 -B regexdata.py --download
```

The [Unicode licence](https://www.unicode.org/license.txt) applies to the
derived data.

```text
UNICODE LICENSE V3

COPYRIGHT AND PERMISSION NOTICE

Copyright © 1991-2026 Unicode, Inc.

NOTICE TO USER: Carefully read the following legal agreement. BY
DOWNLOADING, INSTALLING, COPYING OR OTHERWISE USING DATA FILES, AND/OR
SOFTWARE, YOU UNEQUIVOCALLY ACCEPT, AND AGREE TO BE BOUND BY, ALL OF THE
TERMS AND CONDITIONS OF THIS AGREEMENT. IF YOU DO NOT AGREE, DO NOT
DOWNLOAD, INSTALL, COPY, DISTRIBUTE OR USE THE DATA FILES OR SOFTWARE.

Permission is hereby granted, free of charge, to any person obtaining a
copy of data files and any associated documentation (the "Data Files") or
software and any associated documentation (the "Software") to deal in the
Data Files or Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, and/or sell
copies of the Data Files or Software, and to permit persons to whom the
Data Files or Software are furnished to do so, provided that either (a)
this copyright and permission notice appear with all copies of the Data
Files or Software, or (b) this copyright and permission notice appear in
associated Documentation.

THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF
THIRD PARTY RIGHTS.

IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE
BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES,
OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA
FILES OR SOFTWARE.

Except as contained in this notice, the name of a copyright holder shall
not be used in advertising or otherwise to promote the sale, use or other
dealings in these Data Files or Software without prior written
authorization of the copyright holder.
```
