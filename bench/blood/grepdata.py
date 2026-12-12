"""Deterministic, non-proprietary inputs for the published grep workload shapes.

The Blood compiler checkout and the exact 45.6 MB input are not distributed
with the benchmark. Build a source-like tree, then derive both the large file
and the compressed shards from that same tree. No command under test generates
or preprocesses its own input. Requires Python 3.14+ for compression.zstd.
"""

from compression import zstd
import hashlib
from pathlib import Path
import random


PARTS = (
    "reader lexer parser syntax checker inference lowering effects specialize "
    "runtime verify scanner linker resolver compiler optimizer diagnostics "
    "allocator codegen machine modules packages text errors frontend imports "
    "coverage drivers bytecode interface metadata"
).split()
NOUNS = (
    "token symbol tree pattern expression field declaration binding module "
    "entry value index limit step block node head tail instruction operand "
    "parent child program path package target state offset field environment "
    "record scalar variant union argument parameter error span annotation "
    "vector buffer map file source line column position region effect handler "
    "name type local variable identifier object function closure stack graph "
    "number branch key data context label option bytes string result address"
).split()
VERBS = (
    "emit read check convert sort scan normalize find visit walk build resolve "
    "parse lower inline apply join compare save write report validate intern "
    "copy extend add close insert open push drop remove decode update"
).split()
LARGE = 45_600_000
FILES = 2530
SHARDS = 40
SHARD_BYTES = 524_288


def source(rng: random.Random, package: str, file_no: int) -> bytes:
    """Produce realistic punctuation, identifiers, whitespace and line lengths."""
    choose = rng.choice
    lines = [f"module {package}.part_{file_no}", ""]
    for _ in range(1 + rng.randrange(5)):
        lines.append(f"import {choose(PARTS)}.{choose(NOUNS)}")
    kind = choose(NOUNS).title()
    lines += ["", f"struct {kind} {{"]
    for field in rng.sample(NOUNS, 5):
        lines.append(f"    {field}: {choose(NOUNS).title()},")
    lines += ["}", "", f"enum {kind}Status {{ Pending, Ready, Closed }}", ""]
    # A few large modules, many medium modules, some very short files.
    functions = 1 + int(148 * rng.random() ** 1.8)
    for _ in range(functions):
        lhs, rhs, typ, arg = rng.sample(NOUNS, 4)
        name = f"{choose(VERBS)}_{choose(NOUNS)}"
        if rng.randrange(4) == 0:
            name += "_" + str(rng.randrange(100))
        number = rng.randrange(1, 4096)
        lines.extend([
            f"/// {name.replace('_', ' ').capitalize()} before the next {choose(NOUNS)}.",
            f"fn {name}({arg}: &{kind}, {lhs}: {typ.title()}) -> Result<u64, Error> {{",
            f"    let mut {rhs} = {arg}.{choose(NOUNS)}.get({number});",
            f"    if {lhs} == {rhs} {{",
            f"        return Ok({arg}.{choose(NOUNS)} + {number});",
            "    }",
        ])
        for _ in range(1 + rng.randrange(5)):
            fn = f"{choose(VERBS)}_{choose(NOUNS)}"
            lines.append(f"    {rhs} = {fn}({rhs}, {arg}.{choose(NOUNS)})?;")
        if rng.randrange(35) == 0:
            lines.append(f"    assert({lhs} == {lhs});")
        if rng.randrange(31) == 0:
            lines.append(f"    // keep the {typ} {typ} label in the diagnostic")
        if rng.randrange(13) == 0:
            lines.append(f'    log("λ {name}: expected {typ} → {rhs}");')
        lines += [f"    Ok({rhs}.as_u64())", "}", ""]
    return "\n".join(lines).encode()


def generate(out: Path) -> None:
    """Generate only within the caller's corpus directory."""
    tree, compressed = out / "grep-repo", out / "grep-zstd"
    large = out / "grep-large.blood"
    stamp = out / "grep.sha256"
    signature = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if (stamp.exists() and stamp.read_text().strip() == signature
            and large.is_file() and large.stat().st_size == LARGE
            and sum(p.is_file() for p in tree.rglob("*")) == FILES
            and sum(p.is_file() for p in compressed.glob("*.zst")) == SHARDS):
        return
    tree.mkdir(exist_ok=True, parents=True)
    compressed.mkdir(exist_ok=True, parents=True)
    rng = random.Random(20261212)
    with large.open("wb") as stream:
        for i in range(FILES):
            package = PARTS[i % len(PARTS)]
            directory = tree / package / f"unit{(i // len(PARTS)) % 7:02d}"
            directory.mkdir(exist_ok=True, parents=True)
            stem = f"part_{i:04d}"
            if i % 11 == 0:
                suffix, data = ".md", (
                    f"# {package.title()} implementation notes\n\n" + "\n".join(
                        f"Check the {rng.choice(NOUNS)} before calling the "
                        f"{rng.choice(VERBS)} operation for the {rng.choice(NOUNS)}."
                        for _ in range(5 + rng.randrange(110))
                    ) + "\n"
                ).encode()
            elif i % 17 == 0:
                suffix, data = ".toml", (
                    f'[package]\nname = "{package}"\nversion = "0.{i}.0"\n'
                    f'entry = "{stem}.blood"\n'
                ).encode()
            else:
                suffix, data = ".blood", source(rng, package, i)
            (directory / (stem + suffix)).write_bytes(data)
            if stream.tell() < LARGE:
                stream.write(data[:LARGE - stream.tell()])
        if stream.tell() != LARGE:
            raise ValueError("the source corpus is shorter than the large file")
    with large.open("rb") as stream:
        for i in range(SHARDS):
            block = stream.read(SHARD_BYTES)
            (compressed / f"shard-{i:02d}.blood.zst").write_bytes(zstd.compress(block, level=3))
    stamp.write_text(signature + "\n")


def workloads(out: Path) -> list[tuple[str, list[str]]]:
    """Executable-independent argv, with neither sorting nor a special sink."""
    out = out.resolve()
    tree = str(out / "grep-repo")
    zipped = str(out / "grep-zstd")
    large = str(out / "grep-large.blood")
    lookahead = r"fn [a-z_]+(?=\()"
    backref = r"(\w+) == \1"
    return [
        ("literal", ["fn ", tree]),
        ("files with matches", ["-l", "fn", tree]),
        ("count", ["-c", "fn", tree]),
        ("3-way alternation", ["fn |struct |enum ", tree]),
        ("files", ["--files", tree]),
        ("regex", [r"fn [a-z_]+\(", tree]),
        ("lookbehind", ["-P", r"(?<=fn )[a-z_]+", tree]),
        ("lookahead", ["-P", lookahead, tree]),
        ("backreference", ["-P", backref, tree]),
        ("zstd", ["-z", "fn ", zipped]),
        ("lookahead 45.6 MB", ["-j1", "-P", lookahead, large]),
        ("backreference 45.6 MB", ["-j1", "-P", backref, large]),
        ("word repeat 45.6 MB", ["-j1", "-c", r"\w{5}", large]),
        ("bounded repeat 45.6 MB", ["-j1", "-c", r"[a-z]{10,100}", large]),
        ("unanchored backref 45.6 MB", ["-j1", "-Pc", r"(\w+)\s+\1\b", large]),
    ]
