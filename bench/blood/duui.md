# Browsing a disk usage scan

On macOS, `cdu` opens a read-only browser when its input and output are
terminals and it has a single scan root. From the `bench/blood` directory,
run the following commands with Coil and the package dependencies installed.

~~~sh
python3 -B build.py du
../../build/blood/release/cdu .
~~~

The first frame appears before the scan starts. It shows file, directory
and byte counters as workers finish directories. A path taking more than
two seconds appears below the counters. The final totals include the
hard-link reconciliation step. Press `q` or Escape during a scan to quit.

Use `--no-tui` to print a report on a terminal. Report and limit options,
including `--top`, `--min-bytes` and `-d`, also select noninteractive output.
Use `-f FILE` to browse an ncdu v1 export. Reloading reads that same file.
Imported directory names stay inside the saved tree.

## Keys

| Key | Action |
| --- | --- |
| j, k, ↓, ↑ | Move one row |
| Page Down, Page Up, Ctrl-D, Ctrl-U | Move a page |
| Home, End, 0, G | Jump to the first or last row |
| Enter, l, → | Enter a directory or show file details |
| h, Backspace, ← | Return to the parent within this scan |
| s, A, n, C | Sort by disk size, apparent size, name or item count. Repeat to reverse. |
| a, t, u | Toggle displayed size, directories first or decimal units |
| g | Cycle heat bars and percentages |
| / | Filter by substring as you type. Enter keeps the filter. Escape clears it. |
| i | Show the selected entry's exact byte counts |
| r | Rescan and restore the current location if it still exists |
| ? | Show help |
| `q`, Escape | Quit when browsing without an active filter or overlay |

Directories with one child directory and no other entries fold into one
row. The browser stays within the supplied root. Directory shares use the
current directory as the denominator. A dash marks a shared file whose
charge is larger than the local total. Search folds ASCII case and
compares other UTF-8 text exactly. The filter accepts up to 4,096 bytes.
The browser accepts `-r` and `--read-only`. There is no delete operation.

## Terminal handling and tests

The checked browser drives one scan task and reads progress through per-worker
locks. Canceling a scan asks workers to stop between directories and detaches
the task so a blocked filesystem call cannot delay terminal cleanup.

The macOS adapter in `src/duterm.coil` is the browser's trusted interface.
It uses termios, a fixed-size window query, poll, one-byte reads and a
signal mask. The terminal owner restores the cursor, alternate screen,
input mode and previous signal mask on exit. The browser sanitizes control
characters in names before writing them. A window smaller than 32 columns
or 8 rows shows a resize prompt. The display uses up to 512 columns and
256 rows, with approximate widths for Unicode characters.

~~~sh
python3 -B tests/duui.py --bin ../../build/blood/release/cdu
~~~

The tests use temporary files and pseudo-terminals. They exercise navigation,
sorting, live filters, rescan, resize, import, interrupted and blocked scans,
and terminal cleanup. Add `--reference /path/to/bdu` to check bdu's terminal
activation and help behavior on the same synthetic tree.
