# Comparing cgrep and cfd with upstream search tools

[Blood's bgrep results](https://blood-lang.org/bgrep.md) use
[ripgrep 16.0.0](https://github.com/BurntSushi/ripgrep/releases/tag/16.0.0).
[Blood's bfd results](https://blood-lang.org/bfd.md) use
[fd 10.5.2](https://github.com/sharkdp/fd/releases/tag/v10.5.2).
We also checked [ugrep 7.8.5](https://github.com/Genivia/ugrep/releases/tag/v7.8.5)
as a second search engine.

On the generated corpus, ripgrep matched cgrep on all 15 searches with
unchanged arguments. fd matched cfd on all 10 searches, including every
duplicate path. The four single-worker searches returned paths in different
orders. With the translations below, ugrep returned equivalent records on
all 15 searches. Its file listing uses a content search and one regex
needs the PCRE2 engine for correctness.

## Prepare local executables

Run from `bench/blood` on Apple Silicon macOS. This uses the official
arm64 Darwin executables for ripgrep and fd. Their archive checksums come
from the release metadata for [ripgrep](https://api.github.com/repos/BurntSushi/ripgrep/releases/tags/16.0.0)
and [fd](https://api.github.com/repos/sharkdp/fd/releases/tags/v10.5.2).
The ugrep source checksum comes from the
[Homebrew formula](https://formulae.brew.sh/api/formula/ugrep.json).
The build expects the Apple command line tools and the Homebrew libraries
for PCRE2, XZ, LZ4, Zstandard and Brotli in `/opt/homebrew/opt`.
It writes only under the ignored `build/blood/upstream` directory.

```sh
(
  set -eu
  root=../../build/blood/upstream
  mkdir -p "$root/bin" "$root/search"
  cd "$root/search"
  curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 \
    https://github.com/BurntSushi/ripgrep/releases/download/16.0.0/ripgrep-16.0.0-aarch64-apple-darwin.tar.gz \
    -o rg.tar.gz
  curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 \
    https://github.com/sharkdp/fd/releases/download/v10.5.2/fd-v10.5.2-aarch64-apple-darwin.tar.gz \
    -o fd.tar.gz
  curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 \
    https://github.com/Genivia/ugrep/archive/refs/tags/v7.8.5.tar.gz \
    -o ugrep-v7.8.5.tar.gz
  shasum -a 256 -c <<'EOF'
5a145656d5067144001bfce6648767fd3254599aa736f1ffdb7fb907760b8ca1  rg.tar.gz
81bf98a16d3d7230e4a9123fcede243d71ea31a577113476ed43f1cdf4773162  fd.tar.gz
f080ab6cd9d96a5357570cb60a99e09ebe5eef11cf322c35373dbe815378a1f2  ugrep-v7.8.5.tar.gz
EOF
  tar xzf rg.tar.gz ripgrep-16.0.0-aarch64-apple-darwin/rg
  tar xzf fd.tar.gz fd-v10.5.2-aarch64-apple-darwin/fd
  install -m 755 ripgrep-16.0.0-aarch64-apple-darwin/rg ../bin/rg
  install -m 755 fd-v10.5.2-aarch64-apple-darwin/fd ../bin/fd
  tar xzf ugrep-v7.8.5.tar.gz
  cd ugrep-7.8.5
  ./configure --prefix="$PWD/local" \
    --with-pcre2=/opt/homebrew/opt/pcre2 --with-lzma=/opt/homebrew/opt/xz \
    --with-lz4=/opt/homebrew/opt/lz4 --with-zstd=/opt/homebrew/opt/zstd \
    --with-brotli=/opt/homebrew/opt/brotli
  make -j4
  install -m 755 src/ugrep ../../bin/ugrep
  ../../bin/rg --version
  ../../bin/rg --pcre2-version
  ../../bin/fd --version
  ../../bin/ugrep --version
  /opt/homebrew/bin/zstd --version
)
```

The tested `rg` was revision `669cb4c755` with NEON and PCRE2 10.45 JIT.
Apple Clang 21.0.0 built ugrep with its default `-O2`, NEON, PCRE2 10.49
JIT and Zstandard 1.6.0. ugrep embeds the configured pattern directory,
so its executable checksum varies with the build location.

`rg -z` launches the `zstd` executable for each compressed input.
Both cgrep and ugrep decompress in process.

## Reproduce the checks

Use Python 3.14 or later for the synthetic corpus. The tree generator
checks for 12 GiB of free disk space before creating a new fixture. The
[grep generator](grepdata.py) creates 2,530 source files, 40 Zstandard
shards and a 45,600,000-byte input. The [finder generator](trees.py)
creates 373,809 non-directory entries, including a subtree of 296,111
for the single-worker searches. The files and directory layouts are local
fixtures. [Workloads](workloads.py) specifies the arguments and working
directories for each row.

```sh
python3 -B build.py grep fd
python3 -B corpora.py ../../build/blood/corpus grep fd
python3 -B upstream.py --tools grep fd --list
python3 -B upstream.py --tools grep fd --verify-only
```

The runner sets `LC_ALL=C`, `TZ=UTC`, `PATH=/usr/bin:/bin` and an empty
temporary directory for `HOME` and `XDG_CONFIG_HOME`. For `-z` it prepends
the directory containing `zstd` to both programs' PATH, here
`/opt/homebrew/bin`. Every checked command exited 0 with empty stderr.
Validation compares the full output. For directory searches it sorts
LF-delimited records after capture, retaining duplicates and requiring a
final LF. Single-file searches compare the original bytes. Sorting and
prefix adjustments never run inside the search commands.

### Other comparisons in the bgrep chart

[Blood's additional search comparisons](https://blood-lang.org/bgrep)
include three other command lines. All three matched on this fixture.

| Workload | Command | Notes |
| --- | --- | --- |
| `grep.00` | `/usr/bin/grep -r 'fn ' .` | BSD grep 2.6.0-FreeBSD on this Mac. |
| `grep.03` | `/usr/bin/git grep --no-index -E 'fn \|struct \|enum ' -- .` | Apple Git 2.54.0, without an index. The checker restores the omitted `./` on each result. |
| `grep.04` | `fd -t f '' .` | The same fd 10.5.2 used below. The report calls this comparison `fd-files`. |

The generated tree has regular files and directories only. A tree
containing symlinks, untracked files in a Git index comparison or
different ignore rules could produce different listings.

### ripgrep and ugrep

Ripgrep uses the same arguments and explicit `.` directory as cgrep.
Together the 15 commands produced 67,443,439 bytes per program.
The following changes apply only to ugrep.

| Rows | Arguments and validation |
| --- | --- |
| `grep.00`–`grep.09` | Add `-r` for recursive search. ugrep drops the leading `./` from paths, so restore it once at the start of each output record before comparison. |
| `grep.02` | Add `--min-count=1` to `-c` to omit files with zero matches. |
| `grep.04` | Use `ugrep -r -l --match .` to list all 2,530 nonempty source files. ugrep's `--files` changes Boolean matching. |
| `grep.05` | Add `-P` and keep the regex `fn [a-z_]+\(` unchanged. The default engine missed 2,545 of 86,590 matching lines on this build. |
| `grep.10`–`grep.14` | Replace `-j1` with `-J1 -h`. Uppercase `-J` sets the job count, lowercase `-j` enables smart case, and `-h` suppresses the filename on single-file output. |

Interpret `grep.04` separately. ugrep reads each file until its first
match. An empty file is absent from its results. The other tools can
list paths without reading file contents and include empty files.

The following reproduces the `grep.05` discrepancy on the tested Apple
Silicon build. The default engine exits 1 with empty stdout. PCRE2 prints
the line and exits 0.

```sh
ugrep=../../build/blood/upstream/bin/ugrep
printf 'fn add_expression(\n' | LC_ALL=C "$ugrep" 'fn [a-z_]+\(' || echo "status $?"
printf 'fn add_expression(\n' | LC_ALL=C "$ugrep" -P 'fn [a-z_]+\('
```

### fd

fd and cfd use identical arguments on all ten rows. The full-tree checks
exercise default ignore rules, `-u`, `-H -I -e jpg`, `-H -I -t l`,
`[0-9]\.rs$` and `-t f -t e`. The first four repeat with `-j 1` in
`find/serial`. The two tools each produced 58,517,289 bytes. A single
worker still permits different directory visitation orders between tools,
so the upstream comparison checks the same path multiset on every row.
The separate bfd comparison retains its byte-order check for `-j 1`.

These workloads use a shared subset of the CLIs. fd 10.5.2 includes
`--owner`, `--format`, `--ignore-file`, `--ignore-contain`,
`--batch-size` and `--path-separator`, which cfd lacks. cfd shares
`--tracked` with bfd, while fd 10.5.2 has no such Git index mode.
See [cfd](cfd.md) and [cgrep](cgrep.md) for coverage and other differences.
