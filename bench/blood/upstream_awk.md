# Comparing cawk with other AWK implementations

[Blood's bawk comparison](https://blood-lang.org/bawk) names five
other AWK implementations. We use its macOS versions of mawk and gawk,
its One True AWK revision and its GoAWK and frawk releases. We also
include `/usr/bin/awk`, an older implementation bundled with macOS.

| Program | Version on this Apple Silicon Mac | Executable |
| --- | --- | --- |
| Apple awk | 20200816 on macOS 27.2.1 | `/usr/bin/awk` |
| One True AWK | 20261106, commit `72e9b56` | `one-true-awk` |
| mawk | 1.3.4, 20260302 | `mawk` |
| GNU awk | 5.4.2 with MPFR 4.2.2 and GMP 6.3.0 | `gawk` |
| GoAWK | 1.32.0 | `goawk` |
| frawk | 0.4.8, Cranelift | `frawk` |

**frawk matched cawk on 16 of 23 workloads** with the full fixtures.
Five differences involved numeric output, one involved a header and
one program failed to compile. The [compatibility notes](#frawk-compatibility)
explain why these seven pairs are excluded from timings.

## Build the comparison tools locally

Run the blocks in order from `bench/blood`. The five executables go
under `../../build/blood/upstream/awk/bin`. These commands put sources,
caches and outputs under the same local build directory. They require
Apple command-line tools with Bison, the Homebrew libraries GMP, MPFR and
readline under `/opt/homebrew/opt`, and Go and Rust. This build used
Apple Clang 21.0.0, Go 1.25.5 and Rust 1.72.0 via rustup.

Source archive digests come from the Homebrew formula metadata for
[mawk](https://formulae.brew.sh/api/formula/mawk.json) and
[gawk](https://formulae.brew.sh/api/formula/gawk.json), and the
[crates.io index for frawk](https://index.crates.io/fr/aw/frawk).
The releases are pinned below so an update to a live index does not
silently change which code is built.

```sh
(
  set -eu
  mkdir -p ../../build/blood/upstream/awk
  cd ../../build/blood/upstream/awk
  root="$PWD"
  export HOME="$root/home" TMPDIR="$root/tmp" XDG_CACHE_HOME="$root/cache"
  export CLANG_MODULE_CACHE_PATH="$root/cache/clang"
  export CC=/usr/bin/clang CFLAGS=-O3
  mkdir -p bin "$HOME" "$TMPDIR" "$XDG_CACHE_HOME"
  curl -fsSL --retry 2 --proto '=https' --proto-redir '=https' \
    https://invisible-mirror.net/archives/mawk/mawk-1.3.4-20260302.tgz \
    -o mawk-1.3.4-20260302.tgz
  curl -fsSL --retry 2 --proto '=https' --proto-redir '=https' \
    https://ftp.gnu.org/gnu/gawk/gawk-5.4.2.tar.xz -o gawk-5.4.2.tar.xz
  curl -fsSL --retry 2 --proto '=https' --proto-redir '=https' \
    https://static.crates.io/crates/frawk/frawk-0.4.8.crate -o frawk-0.4.8.crate
  shasum -a 256 -c <<'EOF'
e2c08a77d0a84a01f9be454d1ca3872d4f103f9ada683d075198b0c6e965633d  mawk-1.3.4-20260302.tgz
b95e4909533b5f988c6b5e5539b3b3ddf76e7d7df02ca2e5b5b7d6f62db78e6a  gawk-5.4.2.tar.xz
683934a1e4ffbfe151881e69c1dcdb03d2bb25b32f8ea11186249b7bb64ce03d  frawk-0.4.8.crate
EOF
  tar -xf mawk-1.3.4-20260302.tgz
  tar -xf gawk-5.4.2.tar.xz
  tar -xf frawk-0.4.8.crate
  (
    cd mawk-1.3.4-20260302
    ./configure --prefix="$root/local"
    make -j2
    cp mawk ../bin/
  )
  (
    cd gawk-5.4.2
    CPPFLAGS="-I/opt/homebrew/opt/gmp/include -I/opt/homebrew/opt/mpfr/include" \
    LDFLAGS="-L/opt/homebrew/opt/gmp/lib -L/opt/homebrew/opt/mpfr/lib" \
      ./configure --prefix="$root/local" --with-readline=/opt/homebrew/opt/readline
    make -j3
    cp gawk ../bin/
  )
)
```

The next commands check the exact [One True AWK commit](https://github.com/onetrueawk/awk/commit/72e9b56caddb4a6f8d1405315a5183c26b8650a4)
and verify [GoAWK 1.32.0](https://github.com/benhoyt/goawk/releases/tag/v1.32.0)
using Go's module checksum database.

```sh
(
  set -eu
  cd ../../build/blood/upstream/awk
  root="$PWD"
  export HOME="$root/home" TMPDIR="$root/tmp" XDG_CACHE_HOME="$root/cache"
  export CLANG_MODULE_CACHE_PATH="$root/cache/clang"
  unset CPPFLAGS LDFLAGS CFLAGS
  rev=72e9b56caddb4a6f8d1405315a5183c26b8650a4
  git init -q "one-true-awk-$rev"
  (
    cd "one-true-awk-$rev"
    git fetch --depth=1 https://github.com/onetrueawk/awk.git "$rev"
    git checkout --detach -q FETCH_HEAD
    test "$(git rev-parse HEAD)" = "$rev"
    make CC=/usr/bin/clang HOSTCC=/usr/bin/clang CFLAGS=-O3 a.out
    cp a.out ../bin/one-true-awk
    ../bin/one-true-awk -version
  )

  export GOTOOLCHAIN=local GOENV=off GOTELEMETRY=off
  export GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org
  export GOPATH="$root/gopath" GOCACHE="$root/cache/go" GOBIN="$root/bin"
  go mod download -json github.com/benhoyt/goawk@v1.32.0 >goawk.module.json
  grep -F 'h1:CK/mnBxGsNqX8hdghPIctl2aGIcwfnhT6sv+9M/bY7w=' goawk.module.json
  go install -p 3 -trimpath github.com/benhoyt/goawk@v1.32.0
  "$GOBIN/goawk" --version
)
```

[frawk's build instructions](https://github.com/ezrosent/frawk#building-without-llvm)
cover a Cranelift build with jemalloc on stable Rust. This recipe requires
an existing Rust 1.72.0 toolchain. Rust 1.96.0 rejects two implicit
references through raw pointers in the released `src/interp.rs` and
`src/runtime/str_impl.rs`. The older toolchain builds the unchanged
release with its original `Cargo.lock`.

```sh
(
  set -eu
  cd ../../build/blood/upstream/awk
  root="$PWD"
  CARGO="$(rustup which --toolchain 1.72.0 cargo)"
  RUSTC="$(rustup which --toolchain 1.72.0 rustc)"
  RUSTDOC="$(rustup which --toolchain 1.72.0 rustdoc)"
  export CARGO RUSTC RUSTDOC
  export HOME="$root/home" TMPDIR="$root/tmp" XDG_CACHE_HOME="$root/cache"
  export CLANG_MODULE_CACHE_PATH="$root/cache/clang"
  export CARGO_HOME="$root/cargo-home" CARGO_TARGET_DIR="$root/rust-target-1.72.0"
  export PATH="$(dirname "$CARGO"):/usr/bin:/bin:/opt/homebrew/bin:/usr/sbin:/sbin"
  unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS RUSTFLAGS
  cd frawk-0.4.8
  "$CARGO" fetch --locked --target aarch64-apple-darwin
  "$CARGO" build --release --locked --offline --no-default-features \
    --features use_jemalloc -j4
  cp "$CARGO_TARGET_DIR/release/frawk" ../bin/
  ../bin/frawk --version
)
```

## Check program output

From `bench/blood`, use a release build of cawk and generate both fixture
sizes. The last command checks program results without timing them.
It exits 1 for the seven frawk differences listed below.

```sh
python3 -B build.py awk
python3 -B corpora.py ../../build/blood/corpus awk large
python3 -B run.py --tools awk --list
python3 -B upstream.py --tools awk --verify-only
```

[awkdata.py](awkdata.py) defines the AWK source, flags and fixture
generators. We reconstructed the first ten operations from Blood's
descriptions and used synthetic data throughout. [upstream.py](upstream.py)
runs each pair in the corpus directory with identical AWK arguments,
empty standard input, `LC_ALL=C`, `TZ=UTC`, `PATH=/usr/bin:/bin` and
an empty temporary directory for `HOME` and `XDG_CONFIG_HOME`.

| Workloads | Source and size |
| --- | --- |
| `awk.00`–`08` | Nine programs on 2,000,000 generated log records, 220 MiB |
| `awk.09` | Filter paid orders and sum one column of a 110,585,302-byte CSV file |
| `awk.10`–`15` | Six [frawk programs](https://github.com/ezrosent/frawk/tree/d548b159a5a76c12de508f8bf415fdc09e609f0a/info/scripts) on a generated 57 MiB TSV file |
| `awk.16`–`17` | Full [GoAWK](https://github.com/benhoyt/goawk/tree/0ab4f2e897e874c43835502f186b387a90721b41/testdata) sum loop and Mandelbrot programs |
| `awk.18`–`22` | The first five programs on a 1,132,000,000-byte log |

AWK does not specify the order of `for (k in array)`. The check sorts
complete output lines for `awk.02` and `awk.20` (counts by key),
`awk.07` (word frequency) and `awk.13` (groupby). It preserves duplicate
lines and checks the final newline. The other 19 rows require identical
output bytes in order. In particular, the check never reparses or rounds
numbers. A mismatch rules out timing that pair.

The four generated files used for verification have these SHA-256 digests.

| Input | SHA-256 |
| --- | --- |
| `awk-log.txt` | `c63598454f065792be16528ac3503269447d51f6b7d94ee611534262841e6e73` |
| `awk-orders.csv` | `28dee24bd226861a383c1a478c33a9afc7c342b4974074a00930663955eb8a9c` |
| `awk-metrics.tsv` | `23aacc764440896012467c1ff9d478f04abb8706960564ca12ab0ae68ad8409f` |
| `awk-large.txt` | `7a2aa266df30b07b6bc866f55539e865f99072bc964e0e1cdc2bae0d41e94556` |

## frawk compatibility

The default invocation uses serial execution and the
[Cranelift JIT](https://github.com/ezrosent/frawk/blob/7c49f315a9c54dfd1db9b58fdc1d6df11373232b/src/codegen/clif.rs).
Every new process compiles the program, including each timed invocation
after warm-up. There is no separate precompilation step.

frawk requires a statement terminator after an unbraced loop body
immediately before `}`. For the comparisons against frawk, both cawk
and frawk receive the following program text on the original inputs.

| Rows | AWK program |
| --- | --- |
| `awk.02` and `awk.20` | `{ n[$1]++; } END { for (k in n) print k, n[k]; }` |
| `awk.07` | `{ for (i=1; i<=NF; i++) w[$i]++; } END { for (k in w) print k, w[k]; }` |

The other programs run unchanged. The verifier retains incompatible
pairs in its JSON, skips timing those pairs and exits 1 when any output
differs.

- The CSV sum (`awk.09`), `sum2` (`awk.10`), `groupby` (`awk.13`),
  `complex_sum` (`awk.14`) and `stat_2` (`awk.15`) print computed
  floating-point values. [frawk's conversion](https://github.com/ezrosent/frawk/blob/7c49f315a9c54dfd1db9b58fdc1d6df11373232b/src/runtime/str_impl.rs)
  uses Ryū and strips trailing `.0`. cawk and the other AWKs use the
  default `%.6g` precision for nonintegral values. For example,
  `BEGIN { print 1/7 }` yields `0.14285714285714285` in frawk and
  `0.142857` in cawk.
- The filter (`awk.11`) compares `rate` and `score` in the TSV header
  with numeric constants. The other AWKs compare those strings
  lexicographically and retain that line.
  [frawk's comparison rules](https://github.com/ezrosent/frawk/blob/7c49f315a9c54dfd1db9b58fdc1d6df11373232b/info/overview.md)
  coerce both headings to zero, so it drops the 116-byte line. The
  full filter output measured 25,379,604 bytes from frawk and
  25,379,720 bytes from cawk.
- Mandelbrot (`awk.17`) tests `!width` before initialization. frawk
  exits 1 with `unexpected input to Not: [Null]`. A separate diagnostic
  run with `-v width=600 -v height=300` reaches rendering but prints
  two percent signs for `printf "%%"`. It produces 182,108 bytes,
  including 1,808 extra percent signs. The verifier uses the original
  program with its default dimensions.
