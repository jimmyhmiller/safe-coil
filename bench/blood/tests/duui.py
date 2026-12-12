#!/usr/bin/env python3
"""Drive cdu on a macOS pseudo-terminal. All scanned paths are synthetic."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import struct
import subprocess
import tempfile
import termios
import time


ENTER = b"\x1b[?1049h"
LEAVE = b"\x1b[?1049l"
CSI = re.compile(rb"\x1b\[[?0-9;]*[A-Za-z]")
ROW = re.compile(rb"\x1b\[[0-9]+;1H")


def plain(data):
    return CSI.sub(b"", ROW.sub(b"\n", data)).decode("utf-8")


def require(test, *context):
    if not test:
        raise AssertionError(context)


def modes(fd):
    attrs = termios.tcgetattr(fd)
    # Darwin sets PENDIN itself when the tty returns to canonical mode.
    # This bit tracks pending input and clears on the next terminal read.
    attrs[3] &= ~termios.PENDIN
    return attrs


class Session:
    count = 0

    def __init__(self, binary, cwd, *args):
        self.master, self.slave = pty.openpty()
        self.resize(24, 107)
        attrs = termios.tcgetattr(self.slave)
        attrs[6][termios.VMIN] = 3
        attrs[6][termios.VTIME] = 2
        termios.tcsetattr(self.slave, termios.TCSANOW, attrs)
        self.before = modes(self.slave)
        self.command = [str(binary), *args]
        self.child = subprocess.Popen(
            self.command, cwd=cwd, stdin=self.slave, stdout=self.slave, stderr=self.slave,
            env={**os.environ, "TERM": "xterm-256color"},
        )
        self.data = bytearray()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait(timeout=4)
        os.close(self.master)
        os.close(self.slave)

    def resize(self, height, width):
        shape = struct.pack("HHHH", height, width, 0, 0)
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, shape)

    def receive(self, wait):
        if not select.select([self.master], [], [], max(0, wait))[0]:
            return False
        packet = os.read(self.master, 65536)
        self.data.extend(packet)
        return bool(packet)

    def wait_for(self, token, keys=b"", timeout=4):
        start = len(self.data)
        if keys:
            os.write(self.master, keys)
        end = time.monotonic() + timeout
        marker = token.encode() if isinstance(token, str) else token
        while marker not in self.data[start:]:
            if time.monotonic() >= end or self.child.poll() is not None:
                raise AssertionError((self.command, keys, marker, bytes(self.data[-450:])))
            self.receive(0.05)
        while self.receive(0.012) and time.monotonic() < end:
            pass
        return bytes(self.data[start:])

    def screen(self, keys=b"", token="Sort "):
        frame = plain(self.wait_for(token, keys))
        require("\x1b" not in frame, "unrecognized escape", frame)
        return frame

    def finish(self, event=b"q", status=0, interactive=True, reference=False):
        if isinstance(event, int):
            self.child.send_signal(event)
        elif event:
            os.write(self.master, event)
        stop = time.monotonic() + 3
        while self.child.poll() is None and time.monotonic() < stop:
            self.receive(0.025)
        while self.receive(0):
            pass
        require(self.child.poll() == status, self.command, status, self.child.poll(), self.data[-250:])
        restored = modes(self.slave)
        require(restored == self.before, self.command, self.before, restored)
        if interactive:
            require(ENTER in self.data and LEAVE in self.data, self.command, self.data[-250:])
            if not reference:
                require(b"\x1b[?25h" in self.data and b"\x1b[?2004l" in self.data,
                        self.command, self.data[-250:])
        else:
            require(ENTER not in self.data and LEAVE not in self.data, self.command)
        Session.count += 1


def fixture(cwd):
    tree = cwd / "demo"
    nested = tree / "alpha" / "inner" / "深"
    nested.mkdir(parents=True)
    (nested / "first.txt").write_bytes(b"xyz" * 13000)
    (nested / "second.txt").write_bytes(b"x")
    (tree / "bravo").mkdir()
    (tree / "bravo" / "fruit.txt").write_bytes(b"fruit")
    (tree / "empty").mkdir()
    (tree / "lambda-λ.txt").write_bytes(b"lambda")
    (tree / "to-alpha").symlink_to("alpha")
    with (tree / "sparse.bin").open("wb") as f:
        f.truncate(3200000)
    return tree, nested


def reports(binary, cwd, reference=False):
    # On a tty, explicit report options still select script output.
    for opts in [
        ["--no-tui"], ["--top", "0"], ["-d", "0"], ["-t", "0"], ["--json"],
        ["--tree"], ["--flat"], ["--by-ext"], ["--paths-only"], ["-h"], ["-s"],
    ]:
        with Session(binary, cwd, "-r", *opts, "demo") as s:
            s.finish(b"", interactive=False)
            require(s.data, opts, "empty report")
    if reference:
        with Session(binary, cwd, "-r", "--sort", "name", "demo") as s:
            s.wait_for("read-only")
            s.wait_for("bdu keys", b"?")
            s.wait_for("help", b"?")
            s.finish(reference=True)


def selected(frame):
    return next(line for line in frame.splitlines() if line.startswith("▍"))


def navigation(binary, cwd, tree, nested):
    with Session(binary, cwd, "--sort", "name", "-j", "2", "demo") as s:
        root = s.screen()
        require("Scanning" in root and "[read-only]" in root, root)
        require("/alpha/inner/深" in selected(root), root)
        require(not (modes(s.slave)[3] & (termios.ECHO | termios.ICANON | termios.ISIG)), root)
        require("/bravo" in selected(s.screen(b"j")), "down")
        require("/alpha" in selected(s.screen(b"k")), "up")
        require("/bravo" in selected(s.screen(b"\x1b[B")), "down arrow")
        require("/alpha" in selected(s.screen(b"\x1b[A")), "up arrow")
        inside = s.screen(b"\r")
        require("demo/alpha/inner/深" in inside and "../  parent" in inside, inside)
        require("first.txt" in selected(inside), inside)
        (nested / "added.txt").write_text("new", encoding="utf-8")
        changed = s.screen(b"r")
        require("Scanning" in changed and "added.txt" in changed, changed)
        require("first.txt" in selected(changed), changed)
        require("/alpha/inner/深" in selected(s.screen(b"\x1b[D")), "left")
        require("added.txt" in s.screen(b"\x1b[C"), "right")
        require("/alpha" in selected(s.screen(b"\x7f")), "backspace")
        require("At scan root" in s.screen(b"h"), "scan root")
        require("heat bars" in s.screen(b"?", "Press any key"), "help")
        require("read-only" in s.screen(b"?"), "closing help")
        for key, mode in [(b"s", "size↓"), (b"s", "size↑"), (b"A", "apparent↓"),
                          (b"n", "name↑"), (b"C", "count↓"), (b"t", "mixed"),
                          (b"u", "SI"), (b"a", "apparent")]:
            frame = s.screen(key)
            require(mode in frame and "/alpha" in selected(frame), key, frame)
        for style in ["  ·  bar  ·", "percent", "no bars", "bar + %"]:
            frame = s.screen(b"g")
            require(style in frame, style, frame)
        frame = s.screen(b"/LAM")
        require("1 match" in frame and "lambda-λ.txt" in selected(frame), frame)
        require("/alpha" not in frame and "Enter keep" in frame, frame)
        frame = s.screen(b"\x15" + "λ".encode())
        require("1 match" in frame, frame)
        require("lambda-λ.txt" in selected(s.screen(b"\r")), "keep")
        require("/alpha" in s.screen(b"\x1b"), "clear")
        frame = s.screen(b"/\x1b[200~sparse\x1b[201~\r")
        require("sparse.bin" in selected(frame), frame)
        require("3200000 bytes" in s.screen(b"i", "Press any key"), "file details")
        s.screen(b" ")
        require("Deletion is disabled" in s.screen(b"d"), "read only")
        require((tree / "sparse.bin").stat().st_size == 3200000, "file changed")
        frame = s.screen(b"\x1b/to-alpha\r")
        require("@to-alpha" in selected(frame), frame)
        require("Symbolic link" in s.screen(b"l", "Press any key"), "symlink details")
        s.screen(b" ")
        s.finish()
    with Session(binary, cwd, "-r", "demo/sparse.bin") as s:
        frame = s.screen()
        require("sparse.bin" in selected(frame), frame)
        s.finish(b"\x1b")


def windows(binary, cwd):
    root = cwd / "many"
    root.mkdir()
    for i in range(82):
        (root / f"file{i:03d}").write_bytes(b"row")
    with Session(binary, cwd, "-r", "--sort", "name", "many") as s:
        s.resize(11, 76)
        require("file000" in selected(s.screen()), "top")
        require("file006" in selected(s.screen(b"\x1b[6~")), "page down")
        require("file000" in selected(s.screen(b"\x1b[5~")), "page up")
        require("file081" in selected(s.screen(b"\x1b[F")), "end")
        require("file000" in selected(s.screen(b"\x1b[H")), "home")
        s.resize(4, 24)
        s.screen(token="resize")
        s.resize(12, 90)
        require("file000" in selected(s.screen()), "selection after resize")
        frame = s.screen(b"/does-not-exist")
        require("No matching entries" in frame and "0 matches" in frame, frame)
        frame = s.screen(b"\x15file017\x7f8")
        require("file018" in selected(frame), frame)
        s.finish(b"\x1bq")


def saved_scan(binary, cwd):
    source = cwd / "view.json"

    def write(label):
        root = [{"name": "stored"}, {"name": label, "dsize": 512, "asize": 321},
                {"name": "untrusted\x1b]2;control\x07\n\r\u202e"}]
        source.write_text(json.dumps([1, 0, {}, root]), encoding="utf-8")

    write("first-file")
    with Session(binary, cwd, "-f", source.name) as s:
        frame = s.screen()
        require("Loading scan" in frame and "stored" in frame and "first-file" in frame, frame)
        require("untrusted" in frame and "\x07" not in frame and "\u202e" not in frame, frame)
        write("second-file")
        frame = s.screen(b"r")
        require("second-file" in frame and "first-file" not in frame, frame)
        s.finish()
    source.write_bytes(b"[1,0,{},[]]")
    with Session(binary, cwd, "-f", source.name) as s:
        s.finish(b"", 2)
        require(b"cannot read" in s.data, s.data)


def cleanup(binary, cwd):
    # Hold the scan task inside open(2) while the UI remains responsive.
    os.mkfifo(cwd / "input.fifo")
    for event, status in [(b"q", 0), (b"\x1b", 0), (b"\x03", 130), (signal.SIGTERM, -signal.SIGTERM)]:
        with Session(binary, cwd, "-f", "input.fifo") as s:
            s.wait_for("Loading scan")
            if event == b"q":
                message = plain(s.wait_for("Waiting for input.fifo"))
                require("Loading scan" in message, message)
            s.finish(event, status)
    for event, status in [(b"\x03", 130), (signal.SIGINT, -signal.SIGINT),
                          (signal.SIGTERM, -signal.SIGTERM), (signal.SIGHUP, -signal.SIGHUP)]:
        with Session(binary, cwd, "demo") as s:
            s.screen()
            s.finish(event, status)
    with Session(binary, cwd, "missing") as s:
        s.finish(b"", 2)
        require(b"cannot open scan" in s.data, s.data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", required=True, type=Path)
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    binary = args.bin.resolve()
    with tempfile.TemporaryDirectory(prefix="duui-", dir=binary.parent) as tmp:
        cwd = Path(tmp)
        tree, nested = fixture(cwd)
        if args.reference:
            reports(args.reference.resolve(), cwd, reference=True)
        reports(binary, cwd)
        navigation(binary, cwd, tree, nested)
        windows(binary, cwd)
        saved_scan(binary, cwd)
        cleanup(binary, cwd)
    print(f"Terminal checks passed in {Session.count} pseudo-terminal sessions")


if __name__ == "__main__":
    main()
