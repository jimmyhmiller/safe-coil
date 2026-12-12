"""Fingerprint the data that each executable sees before and after a run."""
import hashlib
import json
import os
from pathlib import Path
import stat

import awkdata
import corpora
import grepdata
import trees
from reference import HERE, sha

# Counts exclude the directory passed on the command line.
TREE_SHAPES = {
    "find": (373_809, 28_934),
    "usage": (141_620, 9_682),
}
SIZES = {
    "grep-large.blood": grepdata.LARGE,
    "access.ndjson": corpora.ACCESS_BYTES,
    "entries.json": corpora.ENTRIES_BYTES,
    "awk-log.txt": awkdata.LOG_BYTES,
    "awk-metrics.tsv": awkdata.TSV_BYTES,
    "awk-large.txt": awkdata.LARGE_BYTES,
}


def inventory(root: Path):
    """Hash relative names and the metadata used by fd/du, in byte order.

    Include link targets and the first path of each hard-link group instead
    of machine-specific inode numbers. Hash ignore rules. The commands
    never open ordinary file contents, so avoid a 6 GiB content read.
    """
    paths = hashlib.sha256()
    groups = {}
    entries = directories = symlinks = hardlinks = serial = 0

    def visit(directory, prefix):
        nonlocal entries, directories, symlinks, hardlinks, serial
        with os.scandir(directory) as scan:
            children = sorted(scan, key=lambda e: os.fsencode(e.name))
        for ent in children:
            path = prefix + os.fsencode(ent.name)
            info = ent.stat(follow_symlinks=False)
            mode = info.st_mode
            name = Path(ent.path)
            if stat.S_ISDIR(mode):
                directories += 1
                paths.update(b"d\0" + path + b"\0")
                visit(name, path + b"/")
                continue
            entries += 1
            serial += path.startswith(b"serial/")
            paths.update(path + b"\0")
            if stat.S_ISLNK(mode):
                symlinks += 1
                paths.update(b"l\0" + os.fsencode(os.readlink(name)) + b"\0")
            elif stat.S_ISREG(mode):
                first = b""
                if info.st_nlink > 1:
                    first = groups.setdefault((info.st_dev, info.st_ino), path)
                    hardlinks += first != path
                paths.update(f"f {info.st_size} {info.st_blocks} {mode & 0o111}\0".encode())
                paths.update(first + b"\0")
                if ent.name in {".ignore", ".fdignore", ".gitignore", "exclude"}:
                    paths.update(sha(name).encode())
            else:
                raise ValueError(f"unexpected file type in generated tree: {name}")

    if root.is_symlink():
        raise ValueError(f"expected a generated directory: {root}")
    visit(root, b"")
    if (entries, directories) != TREE_SHAPES[root.name] or (root.name == "find" and serial != 296_111):
        raise ValueError(f"{root.name} has unexpected counts: {entries}, {directories}, {serial}")
    result = dict(entries=entries, directories=directories, symlinks=symlinks,
                  extra_hardlinks=hardlinks, metadata_sha256=paths.hexdigest())
    if root.name == "find":
        result["serial_entries"] = serial
    return result


def sources(root: Path):
    """Combine the relative names and content digests of the grep files."""
    digest = hashlib.sha256()
    total = count = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"unexpected link in grep corpus: {path}")
        if path.is_file():
            digest.update(os.fsencode(path.relative_to(root)) + b"\0" + bytes.fromhex(sha(path)))
            count += 1
            total += path.stat().st_size
    expected = grepdata.FILES if root.name == "grep-repo" else grepdata.SHARDS
    if count != expected:
        raise ValueError(f"{root}: expected {expected} files, got {count}")
    return dict(files=count, bytes=total, tree_sha256=digest.hexdigest())


def fingerprint(root: Path, suite):
    """Cover only selected inputs. A row without input can run by itself."""
    root = root.resolve()
    inputs = {}
    for row in suite:
        relative = row.cwd.resolve().relative_to(root)
        if relative.parts:
            key = relative.parts[0]
            if key not in inputs:
                if key in TREE_SHAPES:
                    descriptor = json.loads((root / (key + ".json")).read_text())
                    if descriptor != {"fixture": key, "version": trees.VERSION}:
                        raise ValueError(f"unexpected {key} generator stamp")
                    inputs[key] = inventory(root / key)
                else:
                    inputs[key] = sources(root / key)
        elif row.args[-1] in SIZES or row.args[-1] == "awk-orders.csv":
            key = row.args[-1]
            if key not in inputs:
                path = root / key
                size = path.stat().st_size
                if size == 0 or (key in SIZES and size != SIZES[key]):
                    raise ValueError(f"{key} has unexpected size {size}")
                inputs[key] = dict(bytes=size, sha256=sha(path))
    generators = ("grepdata.py", "awkdata.py", "corpora.py", "trees.py", "workloads.py")
    return dict(inputs=inputs, generators={name: sha(HERE / name) for name in generators})
