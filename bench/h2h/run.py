#!/usr/bin/env python3
"""Safe Coil against safe Rust: the same programs, built to the same rules.

    python3 bench/h2h/run.py [RUNS]

Each program in `coil/` has a twin in `rust/src/bin/` that does the same work
the same way. Both sides keep their safety guarantees:

  - Coil: built with `--use safe.check`, and no `unsafe` in the program (the
    library's own `unsafe` is what Rust's standard library is).
  - Rust: every program says `#![forbid(unsafe_code)]`; release mode with Rust's
    defaults, so integer overflow wraps and every index is bounds-checked; one
    codegen unit and fat LTO, matched on Coil's side by `--single-module`, which
    optimizes the program as one LLVM module rather than eight partitions;
    `panic = "abort"`, as Coil's panics abort.

The two outputs must be byte for byte the same before a time counts. Each
program runs RUNS times (default 5), each Coil run followed by its Rust twin's;
the median CPU time (user + system) is reported, and the median wall time
beside it.
"""
import os, statistics, subprocess, sys, time

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(os.path.dirname(here))
coil_dir = os.path.join(here, "coil")
rust_dir = os.path.join(here, "rust")
out_dir = os.path.join(root, "build", "h2h")
runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5
coil = os.environ.get("COIL", "coil")

names = sorted(f[:-5] for f in os.listdir(coil_dir) if f.endswith(".coil"))


def fail(why):
    print(f"h2h: {why}")
    sys.exit(1)


# The rules, before anything is built.
for name in names:
    coil_src = open(os.path.join(coil_dir, name + ".coil")).read()
    if "(unsafe" in coil_src:
        fail(f"coil/{name}.coil uses unsafe")
    rust_path = os.path.join(rust_dir, "src", "bin", name + ".rs")
    if not os.path.exists(rust_path):
        fail(f"coil/{name}.coil has no twin rust/src/bin/{name}.rs")
    if "#![forbid(unsafe_code)]" not in open(rust_path).read():
        fail(f"rust/src/bin/{name}.rs does not forbid unsafe code")

os.makedirs(out_dir, exist_ok=True)
for name in names:
    r = subprocess.run([coil, "build", os.path.join(coil_dir, name + ".coil"), "--release",
                        "--single-module", "--use", "safe.check", "-o", os.path.join(out_dir, name)],
                       cwd=root, capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"coil/{name}.coil does not build under safe.check:\n{r.stdout}{r.stderr}")
r = subprocess.run(["cargo", "build", "--release", "--quiet"], cwd=rust_dir, capture_output=True, text=True)
if r.returncode != 0:
    fail(f"the Rust programs do not build:\n{r.stderr}")


def once(path):
    start = time.perf_counter()
    p = subprocess.Popen([path], stdout=subprocess.PIPE, text=True)
    out = p.stdout.read()
    _, status, usage = os.wait4(p.pid, 0)
    wall = time.perf_counter() - start
    if os.waitstatus_to_exitcode(status) != 0:
        fail(f"{path} exited {os.waitstatus_to_exitcode(status)}")
    return out, usage.ru_utime + usage.ru_stime, wall


def timed(paths):
    # The two run in turn, one run of each at a time, so what else the machine
    # is doing falls on both alike. CPU time is the program's own (user +
    # system, from wait4).
    cpu, wall, output = [[] for _ in paths], [[] for _ in paths], [None for _ in paths]
    for _ in range(runs):
        for k, path in enumerate(paths):
            out, c, w = once(path)
            if output[k] is not None and out != output[k]:
                fail(f"{path} printed different things on different runs")
            output[k] = out
            cpu[k].append(c)
            wall[k].append(w)
    return [(output[k], statistics.median(cpu[k]), statistics.median(wall[k])) for k in range(len(paths))]


def version(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return (r.stdout or r.stderr).strip()


def coil_llvm():
    # the libLLVM the compiler is linked to, which optimizes its code
    exe = os.path.realpath(subprocess.run(["which", coil], capture_output=True, text=True).stdout.strip() or coil)
    tool = ["otool", "-L", exe] if sys.platform == "darwin" else ["ldd", exe]
    for line in version(tool).splitlines():
        if "LLVM" in line:
            return line.strip().split()[0].rsplit("/", 1)[-1]
    return "?"


rustc = version(["rustc", "-vV"])
rust_llvm = next((l.split(":", 1)[1].strip() for l in rustc.splitlines() if l.startswith("LLVM version")), "?")
print(f"coil:  {version([coil, '--version'])} ({coil_llvm()})")
print(f"rustc: {rustc.splitlines()[0]} (LLVM {rust_llvm})")
print(f"runs:  {runs}, the median of each; CPU time (user + system), wall time after it\n")
print(f"{'program':16} {'safe Coil':>10} {'safe Rust':>10} {'Coil/Rust':>10}   {'wall: Coil':>10} {'Rust':>8}")
for name in names:
    (coil_out, coil_t, coil_w), (rust_out, rust_t, rust_w) = timed(
        [os.path.join(out_dir, name), os.path.join(rust_dir, "target", "release", name)])
    if coil_out != rust_out:
        fail(f"{name}: the two print different things\n--- coil\n{coil_out}--- rust\n{rust_out}")
    print(f"{name:16} {coil_t * 1000:8.0f}ms {rust_t * 1000:8.0f}ms {coil_t / rust_t:10.2f}"
          f"   {coil_w * 1000:8.0f}ms {rust_w * 1000:6.0f}ms")
