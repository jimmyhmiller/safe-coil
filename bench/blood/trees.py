"""Build repeatable filesystem workloads on the volume being measured.

The two sets have the leaf counts reported by the Blood site. Directory
fanout, names, extensions, links, permissions and contents are synthetic.
The usage tree actually allocates about 5.9 GiB. Creating a tree never
removes an existing file. Use a fresh directory to change the fixture.
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

VERSION = 1


def directories(root, count):
    """Create exactly count directories below root, in several layers."""
    made = 0
    project = 0
    while made < count:
        p = root / f"pkg-{project:03d}"
        p.mkdir()
        made += 1
        yield p
        for group in ("src", "verify", "builds", "tests", "cache", "data", "assets", ".local"):
            if made == count:
                break
            base = p / group
            base.mkdir()
            made += 1
            yield base
            for i in range(24):
                if made == count:
                    break
                d = base / f"batch-{i:02d}"
                d.mkdir()
                made += 1
                yield d
        project += 1


def populate(root, leaf_count, folder_count, usage=False):
    # Vary the number of files per directory while retaining some empty
    # directories and a tail of much larger ones. The generator is independent
    # of the order in which the operating system enumerates the result.
    ext = ["rs", "js", "jpg", "md", "bin", "h", "py", "rs", "txt", "tmp",
           "c", "csv", "toml", "html", "rs", "JPG", "yaml", "go", "png", "json", "sh"]
    groups = list(directories(root, folder_count))
    weights = [(j * 65537 % 37) + (160 if j % 173 == 5 else 0)
               for j in range(folder_count)]
    total = sum(weights)
    passed = 0
    first = None
    done = 0
    block = memoryview(bytes(range(256)) * 384)
    for directory, weight in zip(groups, weights):
        passed += weight
        target = passed * leaf_count // total
        for i in range(done, target):
            bits = i * 2654435761 & 0xFFFFFFFF
            suffix = ext[(bits >> 7) % len(ext)]
            stem = ("data", "log", "state", "test", "cache", "view", "batch", "text")[(bits >> 14) % 8]
            if i % 73 == 44:
                stem = "." + stem
            if i % 127 == 17:
                stem = "two words"
            if i % 307 == 150:
                stem = "météo"
            name = f"{stem}-{i:06d}.{suffix}"
            dest = directory / name
            if first and i % 137 == 116:
                os.symlink(os.path.relpath(first, directory), dest)
            elif first and i % 891 == 310:
                os.link(first, dest)
            else:
                with dest.open("xb", buffering=0) as f:
                    if usage:
                        # Mean of about 10.9 allocated blocks per name, with
                        # sparse files, hard links, symlinks and empty files.
                        blocks = (bits >> 4) % 23
                        if blocks:
                            n = blocks * 4096 - (bits & 2047)
                            if i % 577 == 421:
                                f.seek(524288)
                            written = f.write(block[:n])
                            if written != n:
                                raise OSError("short write")
                    elif i % 9 != 7:
                        f.write(block[:1 + bits % 227])
                if first is None or i % 2048 == 16:
                    first = dest
                if suffix == "sh" and i % 3 == 1:
                    dest.chmod(0o755)
        done = target
    if done != leaf_count:
        raise AssertionError(done)


def make_find(root):
    # 373,809 non-directory paths plus 28,934 directories. The serial
    # subset shares the same generated names and is nested under the root.
    (root / ".git/info").mkdir(parents=True)
    (root / ".git/info/exclude").write_text("*.bak\n")
    (root / ".gitignore").write_text("*.tmp\ncache/\n")
    (root / ".ignore").write_text("*.bin\n")
    (root / ".fdignore").write_text("!**/view-000006.bin\n")
    (root / "serial").mkdir()
    (root / "extra").mkdir()
    populate(root / "serial", 296_111, 22_920)
    populate(root / "extra", 373_809 - 296_111 - 4, 28_934 - 22_920 - 4)


def make_usage(root):
    populate(root, 141_620, 9_682, usage=True)


def tree(out: Path, name: str):
    target = out / name
    stamp = out / (name + ".json")
    descriptor = {"fixture": name, "version": VERSION}
    if target.exists():
        if (not target.is_dir() or target.is_symlink() or not stamp.is_file()
                or json.loads(stamp.read_text()) != descriptor):
            raise FileExistsError(f"{target} exists without a matching fixture stamp")
        return
    if shutil.disk_usage(out).free < 12 * 2**30:
        raise OSError("use a local volume with at least 12 GiB free for the trees")
    with tempfile.TemporaryDirectory(prefix=f"make-{name}-", dir=out) as tmp:
        root = Path(tmp) / name
        root.mkdir()
        {"find": make_find, "usage": make_usage}[name](root)
        root.rename(target)
        stamp.write_text(json.dumps(descriptor) + "\n")


def find(out):
    tree(out, "find")


def usage(out):
    tree(out, "usage")
