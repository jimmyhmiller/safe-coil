#!/usr/bin/env python3
"""Check and build the selected Safe Coil commands on macOS."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

from reference import BUILD, HERE, PINS, sha, source_hash


def codec_flags():
    # Keep the system codecs dynamic. Avoid loading three separate Homebrew
    # dylibs when their pkg-config installations also provide static libraries.
    for lib in ("libzstd", "liblzma", "liblz4"):
        directory = subprocess.check_output(
            ["pkg-config", "--variable=libdir", lib], text=True).strip()
        archive = Path(directory) / (lib + ".a")
        if archive.is_file() and "," not in str(archive):
            yield "--link-flag"
            yield f"-Wl,-force_load,{archive}"


def build(args, directory, tool):
    name = "c" + tool
    source = f"src/{name}.coil"
    directory.mkdir(parents=True, exist_ok=True)
    sources = source_hash()
    compiler = Path(args.compiler)
    version = subprocess.check_output([compiler, "--version"], text=True).strip()
    driver = sha(compiler)
    print(f"Checking {source}", flush=True)
    subprocess.run([args.compiler, "check", source, "--use", "safe.check"],
                   check=True, cwd=HERE)
    # The package applies race.checked for every build, including a
    # direct invocation of coil without this script.
    flags = []
    if args.sanitize:
        flags += ["-O1", f"--sanitize={args.sanitize}"]
    else:
        flags += ["--release"]
    if tool == "grep" and not args.dynamic:
        flags.extend(codec_flags())
    # Publish only a successful build, including for iterative runs.
    path = directory / name
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        target = Path(temp) / name
        subprocess.run([args.compiler, "build", source, *flags, "-o", target],
                       check=True, cwd=HERE)
        if sources != source_hash() or driver != sha(compiler):
            raise ValueError("Coil sources or compiler changed during build")
        archives = [Path(arg.split(",", 2)[2]) for arg in flags if arg.startswith("-Wl,-force_load,")]
        info = dict(compiler=version, compiler_sha256=driver, sources_sha256=sources,
                    sanitize=args.sanitize, static={p.name: sha(p) for p in archives}, sha256=sha(target))
        stamp = target.with_suffix(".build.json")
        stamp.write_text(json.dumps(info, indent=2) + "\n")
        os.replace(target, path)
        os.replace(stamp, path.with_suffix(".build.json"))
    print(f"{path}  {sha(path)}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tools", nargs="*", help="default: " + " ".join(PINS))
    parser.add_argument("--bin", type=Path, help="default: build/blood/release or sanitizer name")
    parser.add_argument("--compiler", default="coil")
    parser.add_argument("--sanitize", choices=["address", "thread", "undefined"])
    parser.add_argument("--dynamic", action="store_true", help="do not prefer static codec libraries")
    args = parser.parse_args()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        parser.error("this package currently targets Apple silicon macOS")
    args.compiler = os.path.abspath(shutil.which(args.compiler) or args.compiler)
    for tool in args.tools:
        if tool not in PINS:
            parser.error(f"unknown command {tool!r}")
    directory = (args.bin or BUILD / (args.sanitize or "release")).resolve()
    subprocess.run([args.compiler, "--version"], check=True)
    for tool in args.tools or PINS:
        build(args, directory, tool)
