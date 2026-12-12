# cfd

`cfd [options] [pattern] [directory ...]` finds entries by name, path or
metadata. It searches the current directory by default. The first positional
argument is always the pattern. Use `''` as an empty pattern to search one
or more explicit roots. A search returns the entries below each root.

## Build and verify

Run these commands from `bench/blood` on Apple Silicon macOS. The build
uses the installed Coil toolchain and the package's shared native dependencies.
The tests use Python and Git to create temporary fixtures.

```sh
python3 -B build.py fd
cfd=../../build/blood/release/cfd
python3 -B tests/cfd.py --bin "$cfd" --reference /path/to/bfd
```

With the pinned `bfd` 0.1.2 in `../../build/blood/reference`, run
`python3 -B test.py fd` to include the package's checker tests. The build
checks `src/cfd.coil` with `safe.check` and compiles with `race.checked`.
The finder, matchers, Git index reader and command argument expansion run
in checked Coil. Shared platform adapters provide filesystem access, I/O
and process creation. Searches need no external `fd`, `find` or `git`.

## Examples

Try these from the same directory. The first two commands print
`cfd.coil` and `src/fdtime.coil` respectively.

```sh
"$cfd" -C src '^cfd\.coil$'
"$cfd" -t f -e coil --and '^fd' time src
"$cfd" -p -g '**/src/fd*.coil' src
"$cfd" -t f -e py '' tests
"$cfd" -t f -S +1ki -S -20ki '^fd' src
"$cfd" -t f --changed-within '2 days' '' src tests
"$cfd" --tracked -e coil '' src
```

Check whether a name exists with `-q`. This command prints nothing and
exits 0 when `src/fdargs.coil` exists.

```sh
"$cfd" -q '^fdargs\.coil$' src
```

## Matching and traversal

- The default pattern is a regular expression matched against each basename.
  `-F` selects a literal substring. `-g` matches a glob against the whole
  name. Quote globs to keep the shell from expanding them. `*` and `?`
  stay within a path component. A `**` component can span directories.
  Bracket classes and brace alternatives are supported. Repeat `--and`
  to require additional patterns.
- `-p` matches the absolute path, which is required for patterns containing
  `/`. `-a` independently controls whether the output is absolute. `-C DIR`
  changes the working directory before resolving roots or running commands.
- Smart case applies separately to each pattern. An ASCII uppercase letter
  makes that pattern case-sensitive. `-s` and `-i` override smart case.
  Plain substrings, fixed strings and globs fold ASCII. Regular expressions
  with metacharacters use the shared engine's Unicode simple folding.
- Repeat `-e` to accept any of several extensions. Matching ignores ASCII
  case and accepts a leading dot or a compound extension like `tar.gz`.
  Directories can also have matching names. Add `-t f` for regular files.
- `-t` accepts `f` for regular files, `d` for directories, `l` for symbolic
  links, `s` for sockets, `p` for pipes, `b` for block devices and `c` for
  character devices. Repeat these to select several kinds. Use `-t x` for
  executables and `-t e` for empty entries. Combine `-t e` with `-t f` or
  `-t d` to distinguish zero-byte files from empty directories.
- `-S 2ki` means exactly 2,048 bytes. `+` sets an inclusive minimum and
  `-` an inclusive maximum. Repeated bounds intersect. Use an integer
  followed by a unit. `b` means bytes. `k`, `m`, `g` and `t` use powers
  of 1,000. `ki`, `mi`, `gi` and `ti` use powers of 1,024.
- `--changed-within` includes the specified modification time or later.
  `--changed-before` selects earlier times. Both accept UTC dates like
  `2025-03-01`, timestamps like `2025-03-01T12:00:00Z`, or durations
  like `10min`, `2h` and `3d`. Comparisons use whole seconds. A month
  counts as 30 days and a year as 365 days.
- Children of a root have depth 1. Combine `--min-depth` with `-d` for
  a range, or use `--exact-depth` on its own. `--prune` reports matching
  directories and skips their descendants. `-L` follows symlinks and
  checks for cycles along the current path. `--no-follow` restores the
  default. `--one-file-system` stays on the root's device.
- Hidden names and ignored entries are skipped by default. `-H` includes
  hidden names, `-I` disables ignore rules, and `-u` does both.
  `--no-ignore-vcs` keeps `.fdignore` and `.ignore` rules. In descending
  priority, the rule sources are `.fdignore`, `.ignore`, `.gitignore`,
  `.git/info/exclude` and the global Git ignore file under
  `$XDG_CONFIG_HOME/git/ignore` or `~/.config/git/ignore`. Repository
  rules require a Git work tree. Within a priority the last match wins.
- `-E GLOB` excludes matching entries and their descendants. A leading
  slash anchors the glob at the search root. A trailing slash selects
  directories. Repeat `-E` to add exclusions.

## Output and execution

Directories print with a trailing slash. `-0` ends each record with NUL,
including names with newlines. By default `cfd` drops the leading `./`
for an implicit root, except with `-0` or command execution. An explicit
`.` retains it. `--strip-cwd-prefix=auto|always|never` applies only with
an implicit root. Names starting with a dash keep their protective `./`.
`--color auto` highlights the first pattern's match on a terminal. Use
`--color always` or `--color never` to override it.

Use `-x` for one command per result or `-X` to pass a batch of results.
These commands print `fdexec.coil in src` and one filename stem per line.

```sh
"$cfd" '^fdexec\.coil$' src -x /usr/bin/printf '%s in %s\n' '{/}' '{//}'
"$cfd" -g 'fd*.coil' src -X /usr/bin/printf '%s\n' '{/.}'
```

| Placeholder | Expansion for `src/demo.test.coil` |
| --- | --- |
| `{}` | `src/demo.test.coil` |
| `{/}` | `demo.test.coil` |
| `{//}` | `src` |
| `{.}` | `src/demo.test` |
| `{/.}` | `demo.test` |

With no placeholder, paths are appended as separate arguments. `-X`
accepts at most one argument containing placeholders. A quoted `';'`
ends the command if more search arguments follow. Child processes inherit
standard input, output and error. `cfd` passes arguments directly without
invoking a shell. `-l` runs `ls -l -h --` in batches. Command execution
is sequential and conflicts with quiet mode and positive result limits.

## Git index mode

`--tracked` reads the nearest Git work tree's index for each root. It
supports ordinary index versions 2, 3 and 4, including the compressed
pathnames in version 4. A `.git` file can point to a separate Git directory.
A missing index in a repository gives an empty result. Index mode never
falls back to walking the tree.

Only indexed names appear. A tracked file deleted from disk can still
match. Size, time, executable and empty filters need current metadata
and skip missing entries. Hidden names still require `-H` or `-u`.
`-E` and depth limits apply to paths relative to each root. `-t d` selects
submodule entries. Ignore files, directory pruning, `-L` and
`--one-file-system` do not alter the indexed file set. Split and
sparse indexes are outside the reader's supported formats.

## Concurrency and status

`-j 0` selects workers automatically, up to six for name-only walks and
twenty for walks needing more metadata. Explicit counts can reach 256.
Workers reuse path and output buffers. Parallel results can arrive in any
order. Use `-j 1` for serial traversal. `-1` stops at the first match.
`--max-results N` caps the total across roots, with zero meaning unlimited.
A positive limit, quiet mode or command execution selects a single worker.

| Exit | Meaning |
| --- | --- |
| 0 | At least one root was searched, even if nothing matched. In quiet mode a match was found. |
| 1 | No quiet match, no searchable root, failed command or output, or a search error such as an invalid date or a slash in a basename pattern. |
| 2 | Invalid syntax, option combination, argument value or regular expression. |

`--has-results` is an alias for `-q`. Use `--show-errors` to see problems
encountered below a root. Failure to open a root is reported even without
that flag.

## Compatibility and checks

The comparison target is [bfd 0.1.2](https://blood-lang.org/bfd.md).
This build targets Apple Silicon macOS. It omits `--self-update` and
related release-management flags. Neither tool provides an owner filter.

- `bfd` documents a 256-level cutoff. `cfd` can descend further within
  filesystem and operating system limits.
- `-X` collects results across roots, including repeated roots. It
  splits large batches at about 128 KiB of accumulated path data.
  Child programs see inherited output streams here, while `bfd`
  documents piped output.
- Non-ASCII case folding can differ. On `Some.jpg`, `cfd -i '^ſome\.jpg$'`
  matches and `bfd` does not. With `-i -F 'ſome'` the results reverse.

`tests/cfd.py` compares exit codes and complete records, preserving
duplicates and using NUL delimiters for `-0`. Explicit `-j 1` comparisons
also require identical byte order. The suite creates Git indexes in
versions 2 and 4, checks deleted and untracked entries with traversal
flags, and verifies command batching across multiple roots. Separate
checks use 1, 2, 4 and 12 workers on a wide tree with newline-containing
names, multiple directory reads and a branch 270 directories deep.
Both the release and AddressSanitizer builds passed all 245 comparisons
and the four traversal checks. To repeat the instrumented checks, run

```sh
python3 -B build.py fd --sanitize address
python3 -B test.py fd --bin ../../build/blood/address
```

The larger workload checks use synthetic trees whose leaf counts follow
the published comparison. The full tree has 373,809 non-directory entries,
including a 296,111-entry subtree for serial checks. The names, directory
structure, links and ignore rules are generated locally. To check all ten
workloads without timing, use the pinned reference and a release build.
The corpus generator needs Python 3.14 or later.

```sh
python3 -B corpora.py ../../build/blood/corpus fd
python3 -B run.py --tools fd --verify-only
```
