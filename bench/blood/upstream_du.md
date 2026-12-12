# Comparing disk usage

[Blood's disk usage page](https://blood-lang.org/bdu) compares bdu with
macOS `du` and with five programs on Linux. We run all six locally on
the **same APFS tree**. The two programs that sometimes install under
the name `gdu` are distinct. Here `gdu` is GNU coreutils and `gdu-go`
is [the Go disk usage analyzer](https://github.com/dundee/gdu).

| Tool | Version | Command for a total |
| --- | --- | --- |
| Apple du | macOS 27.2.1 | `/usr/bin/du -sk .` |
| [GNU du](https://www.gnu.org/software/coreutils/) | 9.7 | `gdu -s .` |
| [dust](https://github.com/bootandy/dust) | 1.2.8 | `dust -d 0 -cP -o b .` |
| [diskus](https://github.com/sharkdp/diskus) | 0.9.0 | `diskus .` |
| [dua](https://github.com/Byron/dua-cli) | 3.1.1 | `dua aggregate -f bytes .` |
| [gdu](https://github.com/dundee/gdu) | 6.0.0 | `gdu-go -npcs --no-prefix .` |

We let each scanner select its normal worker count. The macOS system
utility and GNU du are single-threaded. Flags disable interactive output,
color and progress, select byte units and request totals. Every command
walks the full tree. Timings include any extra formatting and sorting.

* `du.00` compares the total in the ranked `cdu --no-tui` report with
  the other tool's byte count rounded to the same tenth of a binary unit.
* `du.01` checks the unrounded total in `cdu --json` against the same
  programs. It requires zero scan errors and equal total and disk byte
  counts. Both ranked outputs are checked in full against bdu, allowing
  only the program name and scan duration to change.
* `du.02` through `du.05` compare traditional summaries. macOS reports
  512-byte blocks for `-s`. GNU and Coil default to KiB. The `-sk`
  totals are compared as bytes with the parallel tools. For dua the
  reported component sizes must add up to its total. GNU du and diskus
  provide an exact apparent-byte comparison with `cdu -sb`. Apple's
  `du -A` reports blocks and counts directories differently.
* The human-readable `-sh` test requires the original text. On the
  generated tree GNU du displayed `6.1G` while cdu, bdu and Apple du
  displayed `6.0G`. All the numeric checks agreed. That formatting
  difference stays in the results and gets no timing.

These are totals. They say nothing about agreement on individual
directory rankings. A hard link can be charged to a different directory
depending on traversal order. See [cdu](cdu.md) for the independent
accounting checks and the treatment of hard links.

## Install locally

From `bench/blood` use a Homebrew installation of GNU coreutils with
`gdu` on PATH. Check `gdu --version` for “GNU coreutils”. The other
executables came from the arm64 Golden Gate bottles. To reproduce the
exact versions while available, fetch into a local cache, check each
archive against its Homebrew digest and extract only the named executable.
The commands stop on a newer formula or a different bottle.

```sh
(
  set -eu
  mkdir -p ../../build/blood/upstream/usage ../../build/blood/upstream/bin
  cd ../../build/blood/upstream/usage
  export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ANALYTICS=1 HOMEBREW_CACHE="$PWD/cache"
  brew fetch --force-bottle dust diskus dua-cli gdu
  python3 - <<'PY'
from pathlib import Path
import hashlib
import tarfile

bottles = {
    "dust": ("dust", "321dddc009900b921834f2fc6a91caaaa2dd8d2f4108c6046b2fa6416a5d0d34"),
    "diskus": ("diskus", "f000b3b80dde5ce2889984d9a5b923b580c14929e60d5965ce3b144abc0860b3"),
    "dua-cli": ("dua", "c2acc4ded2a922622a5c435b5e532ef0470b7038eed96c10c93ce7637e3a87df"),
    "gdu": ("gdu-go", "711d3d81dc64fc40d9808e41ae796ed3931ed5d5ea35d183be08aa6af5901ff5"),
}
for formula, (name, expected) in bottles.items():
    pattern = f"*--{formula}--*.arm64_golden_gate.bottle.tar.gz"
    archives = Path("cache/downloads").glob(pattern)
    path, = (p for p in archives if hashlib.sha256(p.read_bytes()).hexdigest() == expected)
    with tarfile.open(path) as bundle:
        member, = (m for m in bundle if m.isfile() and m.name.endswith("/bin/" + name))
        output = Path("../bin") / name
        output.write_bytes(bundle.extractfile(member).read())
        output.chmod(0o755)
PY
)
python3 -B upstream.py --tools du --verify-only
```

The version and SHA-256 of each executable are in the
[raw output checks](results/upstream-du.json). A mismatch makes the
verification command exit nonzero after recording all rows.
