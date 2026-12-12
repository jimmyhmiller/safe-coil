#!/usr/bin/env python3
"""Fetch pinned macOS arm64 Blood releases without running an installer."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

# Official release version, SHA256SUMS.txt archive digest, executable digest.
PINS = {
    "grep": ("0.1.7", "703ec8375514d3df9766e55b6d1fb4808be2fe4a436f2adfa0be6fab77621880",
             "f93298fdfb28bff443b0260eb4390074cc9463a358cc6aef9adf4b6a10504861"),
    "fd": ("0.1.2", "98f58a5f0cd5b16379774e23f280b5c733b6664d188457c47eda6b57d6185a07",
           "cb1d65852b37e4a821bf519df761f2d724e6767fb8132b8e3f8a2ae1972897c8"),
    "du": ("0.1.1", "a38e2f7dbdbd5981c7fcfeecd1b9e95b36fbba3410e3356ab765a8fdd3b3203e",
           "5b5e4ceb14740e88f668617438f5121fe66bcd355877e1cddb14f4398db27906"),
    "jq": ("0.1.1", "925d9e7f916bc19da97105fc5376711c7f9c6b9102b64bdc4a0285b6b08f550f",
           "357ce3b1be61d28cf9029ac1913f10561276338969fdf3816fc3e5ae8f395344"),
    "awk": ("0.1.1", "769563443294f135e85c322ff4a4e6b79a1f6188ca4f543e85c234d59cece025",
            "43a0b95f606d4f245db1fb8b297e9615b0b2b4d33148b1f44fc81e9f419e5c9f"),
}
HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[1] / "build/blood"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def source_hash():
    """Identify the tools and their Safe Coil packages, independent of the checkout location."""
    digest = hashlib.sha256()
    safe = HERE.parents[1]
    for root in (safe, safe / "optional/compression", HERE):
        for file in [root / "Coil.toml", *sorted((root / "src").glob("*.coil"))]:
            digest.update(str(file.relative_to(HERE.parents[1])).encode() + b"\0" + bytes.fromhex(sha(file)))
    return digest.hexdigest()


def build_info(path):
    """Only attach build details when they belong to this executable."""
    stamp = path.with_suffix(".build.json")
    if not stamp.exists():
        return None
    info = json.loads(stamp.read_text())
    if info["sha256"] != sha(path):
        raise ValueError(f"stale build stamp for {path}")
    return info


def verify(directory, tool):
    path = directory / ("b" + tool)
    if sha(path) != PINS[tool][2]:
        raise ValueError(f"unexpected executable digest for {path}")
    return path


def fetch(directory, tool):
    version, expected, exe_sha = PINS[tool]
    name = "b" + tool
    path = directory / name
    if path.exists() or path.is_symlink():
        return verify(directory, tool)
    stem = f"{name}-{version}-macos-arm64.tar.gz"
    url = f"https://blood-lang.org/releases/{name}/v{version}/{stem}"
    archive = subprocess.check_output(["curl", "-fsSL", "--retry", "2", "--max-time", "120",
                                       "--proto", "=https", "--proto-redir", "=https", url])
    if hashlib.sha256(archive).hexdigest() != expected:
        raise ValueError(f"archive digest mismatch for {url}")
    with tarfile.open(mode="r:gz", fileobj=io.BytesIO(archive)) as bundle:
        member, = [x for x in bundle if x.isfile() and Path(x.name).name == name]
        executable = bundle.extractfile(member).read()
    if hashlib.sha256(executable).hexdigest() != exe_sha:
        raise ValueError(f"executable digest mismatch for {url}")
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory) as f:
        f.write(executable)
        f.flush()
        os.fchmod(f.fileno(), 0o700)
        os.link(f.name, path)
    return verify(directory, tool)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory", nargs="?", type=Path, default=BUILD / "reference")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()
    for tool, (v, _, digest) in PINS.items():
        binary = (verify if args.verify_only else fetch)(args.directory.resolve(), tool)
        print(binary.name, v, digest)
