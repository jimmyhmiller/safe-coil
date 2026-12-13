# Five command-line tools in Safe Coil

This package implements the five command-line programs on
[Blood's tools page](https://blood-lang.org/). Each executable runs its own
parser and algorithms. The benchmark runs the released Blood binaries and
independent implementations on the same inputs.

**[Measurements and raw samples](results/README.md)** cover four development
runs with matching output on 67 workloads against Blood. Coil had a
lower median on 63. The upstream comparison checked output only, with
223 matches in 231 comparisons. The results apply to the measured
Apple Silicon Mac and the generated data. The last source changes
were not timed together.
A workload match only verifies the operations exercised by that workload.

| Program | Work it does | Blood release | Other comparisons | Workloads |
| --- | --- | --- | --- | ---: |
| [cgrep](cgrep.md) | Recursive text and regular expression search | [bgrep 0.1.7](https://blood-lang.org/bgrep) | ripgrep, ugrep, Git grep, BSD grep, fd | 15 |
| [cfd](cfd.md) | Parallel and serial file discovery | [bfd 0.1.2](https://blood-lang.org/bfd) | fd | 10 |
| [cdu](cdu.md) | Disk and apparent sizes, rankings, ncdu exchange, [terminal browser](duui.md) | [bdu 0.1.1](https://blood-lang.org/bdu) | Apple and GNU du, dust, diskus, dua, gdu | 6 |
| [cjq](cjq.md) | jq filters over JSON streams | [bjq 0.1.1](https://blood-lang.org/bjq) | jq, jaq | 13 |
| [cawk](cawk.md) | AWK programs over text records | [bawk 0.1.1](https://blood-lang.org/bawk) | Apple awk, One True AWK, mawk, gawk, GoAWK, frawk | 23 |

Each program's guide describes its supported flags, differences and
resource limits. In particular the disk browser is read-only, the tools
omit self-update, the regular expression engine implements a subset of
PCRE2 syntax, and the interpreters bound recursion. Use ordinary care
when passing a command to fd or an AWK program that can invoke a shell.

## Build and try them

Run from this directory on arm64 macOS with the Apple command line tools.
Use [Coil 1cef33996ec2](https://github.com/jimmyhmiller/coil/commit/1cef33996ec2c66474bb6c1f6a90445e2761ae13)
or later for the ownership checks and the fix for printing the smallest
signed integer under sanitizers.

Only `cgrep` needs pkg-config entries for zlib, libzstd, bzip2, liblzma and
liblz4. Its tests use the corresponding command-line codecs and Python
3.14's `compression.zstd`. The benchmark keeps executables and generated
files under `build/blood` at the Safe Coil project root.

```sh
coil --version
pkg-config --modversion zlib libzstd bzip2 liblzma liblz4
python3 -B build.py
work=../../build/blood
bin=$work/release
"$bin/cgrep" -l 'deftrait' src
"$bin/cfd" -e coil '^awk' src
"$bin/cdu" --json --top 3 src | "$bin/cjq" '.file_count'
printf 'a 3\nb 7\n' | "$bin/cawk" '{ s += $2 } END { print s }'
```

Use `python3 -B build.py fd du` to build a subset. The release build uses
`coil build --release`. For cgrep the build prefers local static zstd, xz
and LZ4 archives when present. `--dynamic` leaves the codec libraries
dynamic. Each build records the compiler, source digest, static archives
and executable digest beside the executable.

## Safety and tests

[`Coil.toml`](Coil.toml) applies [`safe.strict`](../../src/strict.coil) to
every build. None of the application modules can use `unsafe`. The tools
import Safe Coil's [checked buffers](../../src/mem.coil),
[file I/O](../../src/io.coil), [filesystem](../../src/fs.coil),
[system interfaces](../../src/system.coil), [processes](../../src/process.coil)
and [terminal](../../src/terminal.coil). Only `cgrep` imports the optional
[compression package](../../optional/compression/src/compression.coil).
Any [Safe Coil application](../../README.md#using-the-library) can import
these modules as source dependencies.

The library's native code and `unsafe` blocks, the compiler, the runtime
and linked libraries remain trusted. `build.py` requests `safe.strict`
explicitly. Coil combines this with the manifest setting in a single pass.
Strict checks ownership and borrowing in the library too. `test.py` also
checks each selected entry point with `safe.check` enabled in a debug build.
[Boundary tests](tests/boundary.py) cover application modules, former
adapter names, private fields and raw calls.

```sh
python3 -B reference.py
python3 -B test.py
python3 -B run.py --list
python3 -B corpora.py "$work/corpus"
python3 -B run.py --verify-only
```

`reference.py` downloads the versioned macOS arm64 archives directly
from Blood and verifies the archive and executable SHA-256 digests.
`--verify-only` checks the local reference binaries offline. A mismatch
stops the runner. The tests generate independent cases in temporary
directories and compare stdout, errors and exit status. For the optional
Unicode 17 grapheme data and One True AWK tables, see the
[search](cgrep.md#unicode-data) and [AWK](cawk.md#larger-checks) guides.
The [jq comparison](upstream_jq.md) runs all seven upstream fixture files
with the same CLI pass criteria across four implementations.

Run the instrumented checks separately from timing. The sanitizer runs
are additional evidence about the executed paths. They cannot prove
safety for every possible input.

```sh
(
  set -eu
  for mode in address undefined thread
  do
    python3 -B build.py --sanitize "$mode"
    python3 -B test.py --bin "$work/$mode"
    python3 -B run.py --bin "$work/$mode" --verify-only
  done
)
```

## What the benchmarks measure

The original compiler tree, benchmark data and some command lines are
unavailable. [workloads.py](workloads.py) defines the local comparisons.
The input generators reconstruct the published workload types. They run
before validation and timing. Allow at least 16 GiB free on a local APFS
volume and use a dedicated corpus directory.

| Input generator | Data |
| --- | --- |
| [grepdata.py](grepdata.py) | 2,530 source-like files, 40 Zstandard shards and one 45,600,000-byte file |
| [trees.py](trees.py) | A file search tree with 373,809 non-directory paths and a 296,111-path subtree for serial searches. A separate disk usage tree has 141,620 non-directory paths, including sparse files, symbolic links and hard links. |
| [corpora.py](corpora.py) | 150,000 API log records in 22,705,322 bytes of NDJSON, plus a 142,781-byte array of 5,000 key-value pairs |
| [awkdata.py](awkdata.py) | A two-million-line log, CSV orders, TSV metrics and a second 1,132,000,000-byte log. The 18 primary workloads include two CPU-only programs. Five log operations repeat on the larger file. |

The file search tree uses 28,934 directories. That yields the 402,743
total entries on the bfd page. Its separate figure of 30,580 directories
is inconsistent with that entry count and the stated 373,809 files.
The directory layout and file contents here are synthetic.

[inputs.py](inputs.py) fingerprints inputs before and after each run.
It hashes file contents for the stream and search inputs. For fd and
du it hashes the data those operations use, including names, file
types, sizes, allocated blocks, link groups, targets and ignore rules.
Inode numbers and absolute paths are machine-specific and excluded.

* Every comparison first captures complete stdout with a zero exit code
  and empty stderr. The runner compares SHA-256 digests. Exact comparisons
  preserve every byte. Unordered results sort LF-delimited records,
  preserving duplicates. Only AWK associative listings and unordered
  directory walks use that allowance. The serial bfd checks use byte
  order. For parallel bgrep directory searches an additional `--sort path`
  run requires byte-identical output, including within-file order.
* For bdu's two ranked reports the comparison normalizes the program name
  and elapsed scan time. Standard summaries compare exactly. The macOS
  `du -sk` total is an independent check. See the disk notes for which
  upstream operations compare only totals.
* Every timed sample starts a fresh process. Each workload alternates
  reference first, then Coil first. Both get the same warmups, empty
  temporary home, C locale, UTC, stdin and output destination. Search
  drains a pipe to prevent early termination on a null sink. The other
  commands write to `/dev/null`. Hashing and sorting take place outside
  the timed region. Use `--sink pipe` to drain all outputs instead.
* A speed ratio is the reference median divided by the Coil median.
  Paired wins count individual rounds. To show noise, the runner
  resamples whole pairs 2,000 times with a fixed seed and reports the
  2.5th and 97.5th percentiles. The intervals describe repeated runs on
  this input, with no claim about other CPUs, filesystems or cold caches.

## Reproduce the comparison

Install the independent tools locally using the notes for
[search](upstream_search.md), [disk usage](upstream_du.md),
[jq](upstream_jq.md) and [AWK](upstream_awk.md). The runner accepts
individual `--tools`, `--rows` and upstream `--rivals` selections.
Both commands below use all rows. Run on an otherwise idle machine.

```sh
results=$work/reproduction
mkdir -p "$results"
python3 -B run.py --rounds 20 --warmups 2 --output "$results/blood.json"
python3 -B upstream.py --rounds 10 --warmups 2 --output "$results/upstream.json"
```

The upstream command continues after a mismatch, excludes that comparison
from timing and returns a nonzero status at the end. Review any
`UNEQUAL` rows. The report checks completion, all requested tools and
workloads, executable and corpus identity, output checks, sample counts
and recomputed statistics.

```sh
python3 -B report.py "$results" --current --write
python3 -B report.py "$results" --current
```

`report.py` expects two complete runs of the current harness. The
[archived samples](results/README.md) predate that format and were
collected in separate runs.
