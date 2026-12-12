# cdu

`cdu` measures space used by files and directories on macOS. With no path
it scans the current directory. The default measure is allocated space.
Use `-a` or `--apparent` for apparent size, the length a reader sees. A
sparse file can have a large apparent size and occupy only a few blocks.

## Build and try it

From `bench/blood` on Apple Silicon, with Coil and the package dependencies
installed, build cdu and try the reports below.

~~~sh
python3 -B build.py du
cdu=../../build/blood/release/cdu

"$cdu" --top 5 src
"$cdu" --tree -d 2 --min-bytes 4KiB .
"$cdu" -skc src tests
"$cdu" -a --flat --sort size --top 10 -E '*.pyc' .
"$cdu" --json --by-ext --top 5 src
~~~

The first command after the build ranks the largest entries in `src`.
The tree example shows up to two levels below the current directory. The
third example prints allocated KiB for each operand and the grand total.
Use `--help` for the flag list and `-V` for the version.

With a single path and both input and output on a terminal, `"$cdu" .`
opens a **read-only browser**. It displays progress while scanning.
Use `j` and `k` to move, Enter to open, `/` to filter, `?` for help
and `q` to quit. There is no delete operation. `-r` and `--read-only`
are accepted for compatibility. See [Browsing a disk usage scan](duui.md)
for the full key map, rescan behavior and terminal limits.

Use `--no-tui` for a ranked report on a terminal. Redirecting stdout,
supplying multiple paths, requesting a report or setting a display limit
also selects noninteractive output.

## Choose a report

| Goal | Options | Behavior |
| --- | --- | --- |
| Find large directories and files | `--top N` | Default 20 per ranking. Files and symlinks share a limit and print under separate headings. |
| Rank directories and files together | `--flat` | One list with a single limit. |
| See the hierarchy | `--tree` | Includes the root and uses indentation and size bars. Unlimited by default. An explicit `--top` counts the root. |
| Group by suffix | `--by-ext` | Sums non-directory entries by their last suffix, folding ASCII case. A leading dot alone or a trailing dot gives `(no ext)`. |
| Feed paths to another program | `--paths-only` or `-0` | One ranked list, unlimited by default. `-0` or `--print0` uses NUL separators so embedded newlines are unambiguous. |
| Read a structured summary | `--json` | Compact JSON with totals, counts, timings and ranked rows. |
| Compare operand totals | `-s` or `--summarize` | One line per operand. Add `-c` or `--total` for the grand total. |

`--sort size` orders larger entries first. `--sort name` orders by path.
`--sort count` puts entries with more descendants first. A directory's
item count includes nested directories. Directory totals already include
descendants, so summing rows in a ranked report can count the same bytes
several times.

`-d N` or `--max-depth N` limits the displayed depth, with the root at
depth zero. `-t SIZE`, `--threshold SIZE` and `--min-bytes SIZE` set a minimum
displayed size. Both filters leave the underlying scan totals intact.
Thresholds accept bytes and binary multiples such as `4K`, `10MiB` and
`1.5G`. For extension groups the minimum applies to the group total.

### Units and totals

Allocated space includes directory allocation and resource forks. Apparent
size uses the main data length and contributes zero for a directory itself.
`--si` uses decimal units in the ranked report and browser.

`-k`, `-m` and `-b` select a tab-separated `du`-style report. Choose one.
`-k` and `-m` round up to whole KiB and MiB respectively. `-b` selects
exact apparent bytes. Without `-s`, these reports print subdirectories
before their parents. `-s` and `-c` default to KiB when no unit is specified.
`-h` or `--human-readable` requests short units for block reports and
selects the ranked report when used alone. Compare the first two totals
below, then check the apparent size with the third command.

~~~sh
"$cdu" -sk src
/usr/bin/du -sk src
"$cdu" -sb src
~~~

### JSON and saved scans

For one root, `--json` includes `root`, `total_bytes`, `disk_bytes`,
`apparent_bytes`, `file_count`, `dir_count`, `symlink_count`,
`error_count` and `scan_ms`. `total_bytes` follows the selected size
measure. The directory count includes the scanned root. `top_dirs` and
`top_files` are separate rankings. `entries` merges them under the same
limit. A true `truncated` flag means more entries matched than are shown.
`--by-ext` adds `by_ext`. With multiple operands the outer object
contains `total_bytes` and a `roots` array.

Use `-o FILE` or `--export-json FILE` to save one scan in ncdu JSON v1.
The export contains the scanned hierarchy even if a display limit was
specified. An existing destination is overwritten. Use `-f FILE` or
`--import-file FILE` to reopen the scan without traversing the saved
paths. Supply no path operands on import. A dash selects stdout or stdin.
This example passes a complete scan directly to a second process.

~~~sh
"$cdu" -o - src | "$cdu" -f - --json --top 3
~~~

The compact `--json` report cannot be reimported. The ncdu v1 reader
loads the document into memory and uses a JSON nesting limit of 128.
It rejects negative sizes, overflowing totals and invalid child names
such as `..` or names containing a slash. Imported names are data.
Rescanning an imported file in the browser reloads that file.

## Links and exclusions

By default a regular file with several names contributes its bytes once,
using its device and inode as the identity. Within a root the first path
in bytewise order represents the file in rankings. Directory item counts
still include the other names. The charge is independent of which worker
finds the file first.

Suppose `demo` contains only two directories. Their files, `a/item` and
`b/copy`, are hard links to the same 100-byte file. The table shows
apparent byte totals under each charging policy.

| Command | `demo/a` | `demo/b` | `demo` |
| --- | ---: | ---: | ---: |
| `cdu -b --hardlink-charge path demo` | 100 | 0 | 100 |
| `cdu -b --hardlink-charge lca demo` | 0 | 0 | 100 |
| `cdu -bl demo` | 100 | 100 | 200 |

`path` is the default. It charges the directory containing the first
path. `lca` charges the lowest common ancestor of all names found in
that root, here `demo`. `-l` or `--count-links` counts each name and
bypasses this choice. Across separate roots, operand order determines
which root receives a hard-linked file's charge. Avoid overlapping
operands when computing a grand total. An ordinary single-link file
listed both through its parent and as a separate operand can count twice.

When importing this example from ncdu JSON, the local `bdu` 0.1.1 reference
charged the first path. The explicit `--hardlink-charge` selector is a cdu
extension.

- Symlinks are measured as links by default. `-L` or `--dereference`
  follows file and directory links, including operands. Revisited
  directories are skipped. With `-Ll`, distinct aliases can be visited
  separately while cycles back to an ancestor are stopped.
- `-x` or `--one-file-system` skips entries on a different device.
- Repeat `-E GLOB` or `--exclude GLOB` to omit matching entries from
  the scan. Quote patterns in the shell. A basename pattern such as
  `'*.tmp'` matches at any depth. A trailing slash as in `'cache/'`
  restricts a match to directories. Patterns with an internal slash
  match the scanned path with a leading `./` removed. `**` can span
  directory boundaries.
- `--exclude-caches` skips child directories whose regular `CACHEDIR.TAG`
  file starts with the standard cache signature. An empty marker does
  not suffice. `--exclude-kernfs` recognizes the literal paths `/proc`,
  `/sys` and `/dev`.

## Implementation and limits

The package uses `race.checked` and the build script also runs
`safe.check`. The checked scanner uses the shared Darwin adapter to
read directory metadata in batches. Workers collect local results,
reconcile hard links after joining and roll up directory totals from
the leaves. For a bounded size ranking, each worker can retain just its
best file candidates plus the entries that need link reconciliation.
Tree reports, browsing, exports and unbounded listings can retain the
whole hierarchy. Byte totals must fit a signed 64-bit integer.

`-j N` or `--threads N` accepts 1 through 256 workers. Zero, the default,
uses the CPU count capped at four to limit contention during bulk
metadata reads. Following symlinks or deduplicating
across multiple operands uses one worker to resolve directory aliases
in traversal order.

This build targets Apple Silicon macOS and has no self-update command.
For noninteractive scans, status 0 means success. Status 1 indicates
a partial scan or failed report write. Status 2 covers invalid options,
a missing root, invalid imported data or a failed export. Check
`error_count` before using a partial JSON total.

## Tests

With the pinned macOS `bdu` 0.1.1 binary in the shared reference
directory, run these from `bench/blood`.

~~~sh
cdu=../../build/blood/release/cdu
ref=../../build/blood/reference/bdu
python3 -B tests/cdu.py --bin "$cdu" --reference "$ref"
python3 -B tests/duui.py --bin "$cdu" --reference "$ref"
~~~

The disk tests create temporary trees with sparse files, resource forks,
hard links, symlinks, a FIFO and cache markers. They compare reports and
exit statuses with `bdu`, check independently computed byte totals and
`/usr/bin/du -sk`, exchange ncdu files in both directions and compare
bounded rankings against full rankings across worker counts. The browser
tests use pseudo-terminals to exercise navigation, resize, cancellation
and terminal restoration.
