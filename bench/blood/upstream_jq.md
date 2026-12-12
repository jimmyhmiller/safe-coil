# Comparing cjq with jq and jaq

On macOS arm64, **jq 1.8.2 and jaq 3.2.0 each matched cjq on all 13
workloads**. Each program wrote 94,709,758 bytes of stdout across the 13
commands. Every invocation exited 0 with empty stderr. The comparison used
the complete bytes, including whitespace, escaping, record order and object
key order. It required no output normalization or changes to the arguments.

[Blood's bjq comparison](https://blood-lang.org/bjq) uses Homebrew jq 1.8.2
and mentions jaq 3.2.0 in an earlier comparison of three filters. Here both
programs run every filter. We use the official Apple Silicon releases.
The jq executable links only libSystem on this Mac. Blood's Homebrew build
also loads libjq and Oniguruma dynamically.

## Install the comparison tools locally

Run from `bench/blood`. The checksums come from
[jq's release checksums](https://github.com/jqlang/jq/releases/download/jq-1.8.2/sha256sum.txt)
and the [jaq release asset digest](https://api.github.com/repos/01mf02/jaq/releases/tags/v3.2.0).
The commands verify both files before installing them under the ignored
`build/blood/upstream/bin` directory. They leave the system PATH unchanged.

```sh
(
  set -eu
  root=../../build/blood/upstream
  mkdir -p "$root/bin" "$root/jq-release"
  cd "$root/jq-release"
  curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 \
    https://github.com/jqlang/jq/releases/download/jq-1.8.2/jq-macos-arm64 \
    -o jq-macos-arm64
  curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 \
    https://github.com/01mf02/jaq/releases/download/v3.2.0/jaq-aarch64-apple-darwin \
    -o jaq-aarch64-apple-darwin
  shasum -a 256 -c <<'EOF'
2d75340ba57a4b4b4c8708a21c2dc8e958a48aaa8bba13b27f77f6e4c0eca07e  jq-macos-arm64
646dccce6fc943852310dd457640c4abf3f837b0fb12417cb1240b8f384e7cce  jaq-aarch64-apple-darwin
EOF
  install -m 755 jq-macos-arm64 ../bin/jq
  install -m 755 jaq-aarch64-apple-darwin ../bin/jaq
  ../bin/jq --version
  ../bin/jaq --version
)
```

## Inputs and filters

The generator uses the published record counts, file sizes and field names.
The records themselves are synthetic. A request has an ID, UTC timestamp,
nested user ID and name, status, path, duration and tags. The data includes
Unicode, escaped quotes and changes to key order.

```sh
python3 -B build.py jq
python3 -B corpora.py ../../build/blood/corpus jq
python3 -B run.py --tools jq --list
shasum -a 256 ../../build/blood/corpus/access.ndjson ../../build/blood/corpus/entries.json
python3 -B upstream.py --tools jq --verify-only
```

| File | Records | Bytes | SHA-256 |
| --- | ---: | ---: | --- |
| `access.ndjson` | 150,000 | 22,705,322 | `252950e554779244dab219e9d2351603197c2e4feac71a5014f5c2c4225e25e0` |
| `entries.json` | 5,000 entries in one array | 142,781 | `1cbc6710c047970671043e30414a22198e04a22ecf51ff8522bf8904d60f5c69` |

All three programs use [the same argument lists](workloads.py) from the
corpus directory with `LC_ALL=C` and `TZ=UTC`. Only `jq.04` reads
`entries.json`. Every other row reads `access.ndjson` directly.

| Rows | Operations |
| --- | --- |
| `jq.00`–`jq.04` | Raw name projection, sorted-key name projection, select and project, compact reformatting, and `from_entries` |
| `jq.05`–`jq.08` | Slurped length, count of status codes ≥400, first request ID, and first request ID after reversing |
| `jq.09`–`jq.12` | Increment each duration, count requests by status, emit complete status groups, and emit the reversed array |

The last four filters are local choices that exercise updates, grouping and
full-array output. Agreement on these inputs covers only the benchmark.
[The cjq compatibility report](cjq.md) covers other jq features and limits.

## Compatibility with jq 1.8.2

The [fixture runner](tests/jq_upstream.py) applied the same rules to each
executable on all seven [jq 1.8.2 test files](https://github.com/jqlang/jq/tree/jq-1.8.2/tests).
It ran one process per filter, serially. These counts measure compatibility
separately from the 13 performance workloads.

| Fixture file | Cases | jq 1.8.2 | cjq 0.1.0 | jaq 3.2.0 | bjq 0.1.1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `base64.test` | 10 | 10 | 8 | 6 | 8 |
| `jq.test` | 550 | 545 | 496 | 372 | 331 |
| `man.test` | 231 | 231 | 230 | 209 | 181 |
| `manonig.test` | 19 | 19 | 19 | 16 | 16 |
| `onig.test` | 47 | 47 | 47 | 38 | 42 |
| `optional.test` | 2 | 2 | 2 | 2 | 1 |
| `uri.test` | 20 | 20 | 14 | 14 | 14 |
| **Total** | **879** | **874** | **816** | **657** | **593** |

**cjq passed 224 cases that bjq missed.** Both passed 592 and both missed
62. The only case bjq passed that cjq missed was
`reduce range(10000) as $_ ([]; [.]) | contains([[]])`. jq and bjq return
`true`. cjq reports that the result is nested too deeply and exits 5 at its
documented limit of 1,024 generated container levels.

Every cjq pass was also a jq pass. The five cases that jq itself missed
are a consequence of the rule requiring exit 0. Four destructuring filters
expect no output and raise runtime errors. Another prints `"hi there!"` and
then raises an error. Both jq and cjq emitted the expected values and
exited 5 on all five. The [upstream C harness](https://github.com/jqlang/jq/blob/jq-1.8.2/src/jq_test.c)
can accept an error after the expected sequence.

For the 860 ordinary filters the runner checks exit 0 and compares the
ordered sequence of JSON values. It compares numbers by value, ignores
object key order and checks strings exactly, including caught error messages.
For the 19 expected compilation failures it requires exit 3, empty stdout
and a diagnostic. All four CLIs accept `-c -- FILTER`. The runner adds
`-L tests/modules` for jq, cjq and jaq. bjq lacks `-L`, so it gets the same
fixtures without that option.

Each process has a two-second timeout and a 4 MiB limit per output file.
The runner checks resident memory periodically and stops a process if a
sample exceeds 512 MiB. It uses temporary files and disables core dumps.
Resource stops count as misses and can vary by host.

* cjq returned different values 47 times and exited 5 on 16 cases.
* bjq returned different values 49 times, exited 3 on 220 ordinary filters
  and exited 5 on 12. Four filters timed out and one hit the memory guard.
* jaq returned different values 72 times and a different result count seven
  times. Fourteen outputs used [XJON](https://gedenkt.at/jaq/manual/#xjon)
  extensions that the JSON comparison rejects. It exited 3 on 68 ordinary
  filters, exited 5 on 47 and accepted seven expected compilation failures.
  Six deep constructions ended in SIGABRT and one case hit the memory guard.

### Reproduce the comparison

After building cjq and installing jq and jaq locally as above, run from
`bench/blood`. The commands fetch the pinned bjq release and extract the
test directory from the [official jq source archive](https://github.com/jqlang/jq/releases/tag/jq-1.8.2).
The runner exits 1 when any fixture differs. Add `--failures` to see the
filters and which fixtures other tools passed that cjq missed.

```sh
(
  set -eu
  root=../../build/blood
  python3 -B -c 'from reference import BUILD, fetch; fetch(BUILD / "reference", "jq")'
  fixtures=$(mktemp -d "$root/upstream/jq-tests.XXXXXXXX")
  (
    cd "$fixtures"
    curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 \
      https://github.com/jqlang/jq/releases/download/jq-1.8.2/jq-1.8.2.tar.gz \
      -o jq-1.8.2.tar.gz
    shasum -a 256 -c <<'EOF'
71b8d6e8f5fe81f6c6d0d110e3892251f6ce76ed095abd315e26e6e1193af3af  jq-1.8.2.tar.gz
EOF
    tar -xzf jq-1.8.2.tar.gz jq-1.8.2/tests
  )
  python3 -B tests/jq_upstream.py --compare "$root" --test-dir "$fixtures/jq-1.8.2/tests"
)
```

For a single executable, replace `--compare "$root"` with `--bin PATH`.
Add `--without-module-path` for bjq.
