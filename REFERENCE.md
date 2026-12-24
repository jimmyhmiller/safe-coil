# Safe Coil reference

New to Safe Coil? Start with the [two runnable examples](README.md).

- [Diagnostics](#diagnostics) · [Combining metaprograms](#using-safe-coil-in-a-project-plan)
- [Borrowing and ownership](#what-the-checker-enforces)
- [Library](#using-the-library) · [Buffers and I/O](#buffers-and-system-interfaces) · [Collections](#collections-ownership-and-concurrency) · [Linear types](#linear-values)
- [Measurements](#cost) · [Example programs](#programs) · [Threads](#threads)
- [Tests](#testing) · [Model](#the-model) · [Limitations](#what-is-left-out)

## How the pieces fit together

Keep `meta-meta-coil` beside this checkout. [Coil.toml](Coil.toml) declares
it as the `interop` dependency. Safe Coil works independently of Live.

- `src/checking.coil` holds the rules, as a library: `check-modules` checks the
  modules it is given, and names those that may vouch with `(unsafe …)`.
- [`safe.strict`](src/strict.coil) applies those rules to an application and
  its libraries. Only designated Safe Coil library modules may vouch. The
  [five command-line tools](bench/blood) use this policy for every build.
- `src/check.coil` is the checker that applies them to a whole program. A
  program compiled with `--use safe.check` (or that lists it under
  `[metaprograms] use` in its `Coil.toml`) has every function of its own modules
  checked, and any of them may vouch. A Roc-style platform calls
  `check-modules` itself, on its application, which may not vouch (see
  coil-experiments' `src/experiments/platforms`).
- `src/` also holds the small library safe code is written with. The checker
  checks the library too: what it does with raw memory sits inside `(unsafe …)`.
- `model/` is where the rules were worked out first, in PLT Redex, and the
  checker is tested against it.

```coil
(module example.main)
(import "safe.box" :use [Box])
(defstruct Pt [(x i64) (y i64)])
(defn bump [(p (mut Pt))] (-> void) (set! (.x p) (+ (.x p) 1)))
(defn main [] (-> i64)
  (let [(mut b) (Box::new (Pt :x 1 :y 2))
        r (Box::get b)]
    (bump (mut (Box::get-mut (mut b))))
    (.x r)))
```

```
$ coil check example.coil --use safe.check
error[S0001]: cannot borrow `b` mutably while `r` holds a shared borrow
  --> example.coil:8:30
  |
7 |         r (Box::get b)]
  |           ------------ `r` borrows `b` here
8 |     (bump (mut (Box::get-mut (mut b))))
  |                              ^^^^^^^ `b` is borrowed mutably here
9 |     (.x r)))
  |         - `r` is used again here
  |
  = help: move `Box::get-mut` after the last use of `r`
```

## Diagnostics

Start with the `^^^` expression. In the example above, `Box::get-mut`
needs mutable access to `b`. The `---` labels show where `r` borrowed `b`
and why that borrow is still active. If you need the
original `x`, copy it before calling `bump`. If you want the updated `x`,
move the call to `Box::get` after `bump`.

### JSON for editors and agents

```sh
coil check example.coil --use safe.check --lint-param safe.diagnostics=json
```

The same option works with `safe.strict`. Omit `--use` if your project
already enables the checker. Safe Coil writes one JSON object per line to
stdout, keeps the human diagnostics on stderr and still fails the check.
A successful check produces no Safe Coil records. Check the exit status
too. Coil's own errors can prevent the checker from running, and other
metaprograms can write to stdout.

Here is the [ticket example](README.md#linear-types) with line breaks
added for readability.

```json
{
  "source": "safe",
  "version": 1,
  "severity": "error",
  "code": "S0601",
  "message": "linear value `ticket` of type `Ticket` must be consumed before leaving scope",
  "primary": {"file": "src/main.coil", "line": 14, "column": 9, "end_line": 14, "end_column": 15},
  "label": "",
  "related": [],
  "help": "call redeem",
  "details": {"type": "sketch.main.Ticket", "binding": "ticket"}
}
```

Use `source`, `version` and `code` for matching. The wording of `message`
and `help` may change. Readers should ignore extra fields.

- `primary` locates the offending expression. Lines and UTF-8 byte
  columns start at 1. The end is exclusive. A span is `null` when Coil
  has no source location. `label` is the text the terminal writes beside
  it, or empty.
- `related` is an ordered list of `{role, span, message}` objects. For a
  borrow conflict, follow `borrow` and any `reborrow` entries to the
  later `use`, next `loop` iteration, `argument` or `drop` that keeps
  the borrow alive.
  When a linear value is dropped and Coil cannot tell which of several
  bindings of its type it was, each is a `candidate`. A declaration that
  cannot expand, such as a malformed `deffn`, is located at the whole
  declaration, with the part that is wrong as `here`.
- `details` contains string values specific to the rule. Borrow conflicts
  identify the requested `access`, the `place` it touches, the `borrowed`
  place and its `borrow_kind` (`shared` or `mutable`). A named borrow
  includes its `holder`. Calls can include `callee`, `first_argument` and
  `second_argument`. Argument numbers start at 1 and exclude type arguments.
  Type errors include the qualified `type` when available.

### Error codes

| Codes | What to check |
| --- | --- |
| `S0001`, `S0002` | A mutable borrow overlaps a shared or mutable borrow, respectively. |
| `S0003`–`S0006` | A borrow prevents a read, assignment, move or mutable match, respectively. |
| `S0007` | Arguments or fields need conflicting access. |
| `S0010`–`S0014` | A borrow outlives its owner, a result breaks its borrowing contract, or a load copies an owner. |
| `S01xx` | The definition does not satisfy an annotation such as `:safe/keeps`. |
| `S02xx` | A view or trait object could be stored, copied, reassigned or sent to another thread. |
| `S03xx` | Arena storage or thread sharing violates a type's requirements. |
| `S04xx` | An operation requires `unsafe`. The suggested fix depends on the module's policy. |
| `S05xx` | A declaration, private operation or checker configuration violates the library policy. |
| `S06xx` | A linear value might be copied or dropped without being consumed. |
| `S07xx` | A closure or macro invocation is invalid. |
| `S08xx` | Safe Coil cannot check this form. |
| `S09xx` | The checker, target or library setup prevents checking. |

## Using Safe Coil in a project plan

Import [safe.interop](src/interop.coil) when the project chooses what to
check. The import registers no hook. Include `(pass)` or `(with-opaque)`
from that module in a checked `interop.plan`. Both declare the checker
`safe.ownership` and use the same [library policy](src/library.coil) as
`safe.strict`. The project supplies the following relations.

| Input | Meaning |
| --- | --- |
| `Surface one Modules` | Checked modules, including the actual bodies a transform produced. |
| `Scope many Module` | Modules on this surface to check. Supply the application and any safe libraries in this submission. |
| `Opaque many Name` | For `with-opaque`, qualified struct and function names whose representations or implementations the platform keeps private. |

A misspelled module or private declaration is an error. An empty scope
allows a host-only edit. The project decides when that is appropriate.
A transform can publish its implementation bindings for the project to
review before constructing `Surface`. Safe Coil then checks the selected
bodies with their original source locations. Only designated Safe Coil
library modules may vouch for unsafe code.

See the [Live and Safe example](https://github.com/jimmyhmiller/meta-meta-coil/tree/main/examples/live-safe) for a project
that runs ownership and platform access checks together. For ordinary
whole-program builds, `--use safe.check` and `--use safe.strict` still work.

## What the checker enforces

The compiler already refuses a use of a moved owner, a write through a shared
reference, and a reference stored in a struct, a sum or a container. The checker
adds the rest of the model:

- **Loans.** A reference holds a loan on the place it came from for as long as
  the name bound to it is still used: until its last use, not the end of its
  scope. A name used in a loop counts as used for the whole loop. A place is
  not read while lent exclusively, and not written, moved, or lent exclusively
  while lent at all. Two fields of one struct are separate places. Two things
  keep a loan past its holder's last use: a reference borrowed through the
  holder that is itself still used, and a view that is dropped (a held lock, an
  exclusive slice), which keeps its loans until its scope ends because its
  drop may use what it borrowed.
- **Arguments.** Each argument's loans are alive while the later ones are
  evaluated. One lent exclusively is only reserved meanwhile (two-phase
  borrows): the later arguments may read what it lends, so `(set! (mut v) i (+
  (get v i) 1))` and `(Vec::push! (mut v) (len v))` are fine, and may not change
  or move it; when the call begins, no other argument may still hold a loan on
  it, so `(f (mut p) (borrow p))` is refused. Plain data passed by value is
  copied, so nothing stays lent: `(f p (mut p))` is fine, and `f`'s first
  parameter keeps the old value. This needs a Coil from 2026-12-24 or later
  (`8dc70663`); an older one passes plain data where it lies.
- **No escape.** A reference cannot leave the scope of the local it refers to: not
  as the value of a `let`, a `block`, a `break` or a function, and not as a
  reference to a temporary.
- **Results.** A reference a call returns borrows from every argument the call
  took by reference, unless the function says which with `:safe/borrows`:
  `(defn lookup :safe/borrows "doc" [(doc (ref Json)) (path (ref (Vec Str)))]
  (-> (Maybe Json)) …)` borrows from `doc` alone, so the path can be a temporary.
  The body is held to it: it may give back nothing the other parameters were
  lent. `Map::at` borrows from the map, not the key.
- **Temporaries.** Coil keeps a temporary that owns something until the
  statement it was made in ends, and a `let` bound to a reference keeps the
  temporaries of its initializer for as long as the `let` runs. So
  `(primitive/load (Box::get (Box::new 1)))` reads a live box, and a lock taken
  and read in one expression is held for the read. A reference into such a
  temporary must not leave its statement: it is not a function's result, not
  the value of a `block` or a `break`, and not held by a view that a `let`
  binds, since a `let` bound to anything but a reference ends its
  initializer's temporaries. A temporary of plain data lives as long as the
  function's frame.
- **Match.** A `match` on a name lends the parts of the payload that own something
  to the arm, where they lie. The matched place stays lent to those names while
  they are used, so the variant cannot be replaced under them; an arm whose
  names are not used again may move what it matched, as `(match o (Some [_] o)
  (None [] …))` does. `(match (move x) …)` consumes x instead.
- **Names.** A later use is a use of the same binding: a `let` or an arm that
  binds the name again starts another, and the one outside is no longer used
  inside it. A `let` copies plain data, a number or a struct of plain data, so
  `(let [next (.next (Pool::at p h))] …)` holds no loan on `p`.
- **Views.** A struct marked `(impl View TYPE)` stands for the references it was
  made from, as a held lock or a slice of a list does. A call that returns one
  keeps what it took by reference lent for as long as the view lives. A view is
  a local, an argument or a result: it is not stored in a struct, a variant or
  a place, and not passed for a type parameter, so it reaches no container and
  no other thread. A view made from an exclusive reference gives exclusive
  access, so its type must be one that is moved (one with a `Drop`), never
  copied.
- **Views built from parts.** A struct or variant of a view type built in the
  program holds the loans of every part it was built from, as a call that
  returns a view does, and each part's loans are alive while the later parts are
  evaluated. A variant of a sum that is a view may hold views, as a struct that
  is one may: a tree whose nodes borrow is such a sum.
- **Arenas.** A list or a box in an arena (`(VecIn T ArenaRef)`, `(BoxIn T
  ArenaRef)`) is a view that keeps the arena lent, shared: many live at once,
  none outlives the arena, and `Arena::reset!` lends the arena exclusively, so
  it is refused while anything in the arena is alive. An arena drops nothing it
  holds: its memory comes back all at once. So what is put in one owns nothing
  outside it: plain data, references, other lists and boxes in the arena, and
  structs, sums and views of those with no drop of their own (a type marked
  `InArena` holds only such things). A box in an arena may hold a view, a node
  of a tree in the arena, and then holds that view's loans too.
  Allocating changes an arena though it is lent shared, so an arena is
  `OneThread`: `par` hands its other thread no shared reference to anything that
  reaches one (through fields or type arguments), nor a view of one. Lending an
  arena to the other thread exclusively, `(par (fill (mut a)) …)`, is how each
  thread gets its own, as Rust's `&mut Bump` is `Send` and `&Bump` is not.
- **Allocators.** A collection's allocator is a type parameter, trusted to give
  memory nothing else uses, so only `safe.alloc` implements `Alloc`; any other
  allocator comes in as a `Lease`, which `unsafe` code vouches for.
- **What a function keeps.** A view is not passed for a type parameter, which
  could store it, unless the function says `:safe/keeps "x"`: it puts `x` only
  into the view it returns, which then holds `x`'s loans. The checker cannot see
  where `x` goes, so such a function's whole body is one `(unsafe …)`.
  `BoxIn::in-arena` is one: it is how a tree's nodes are put in an arena.
- **A view local given another view.** `(set! s VIEW)`, for a local `s` that
  holds a view, is allowed when VIEW carries only loans `s` already holds: `s`
  keeps them alive as long as it lives, so what either view refers to stays
  lent. A slice of a `Vec` may move along that `Vec`; one given a slice of
  another `Vec` is refused. Only a view local is given another: `set!` on a
  reference local writes through it, so a reference is never rebound.
- **Closures.** Each lambda is a type of its own: a struct of what it
  captured, implementing the closure trait `deffn` declared, whose `run` is the
  lambda's body, checked as any method is. One that borrows (`lambda`) is a view
  built from a view of each capture, so it keeps each lent, shared or
  exclusively, until its last use, and is moved, never copied. One that owns
  what it captured (`lambda-own`) holds no reference, so it can be stored,
  returned and sent to another thread.
- **Closures given to generic code.** A type parameter bounded by a closure
  trait, `[(F Step)]`, stands for a closure that may borrow, so inside the
  function it is used as a view is: called and passed on, never stored, assigned
  or moved out of where it lies. A closure of that trait, a view, may then be
  lent to the function's `(mut F)` or `(ref F)` parameter, as it may not be lent
  to any other type parameter. Without the first rule a generic function could
  swap two closures of one lambda, each then holding captures lent to the other's
  name.
- **What a view type says.** Only the module that declares a view may say of it:
  `QuietDrop`, its drop uses nothing it borrowed, so its loans end at its last
  use; `SharedView`, it gives only shared access, so it may be copied even when
  made from an exclusive reference (a function taking `(mut c)` may give back a
  `Maybe`, as Rust's `fn get(&mut self) -> Option<&V>` does); `CrossThread`, it
  may be lent to `par`'s other thread; `OneThread` (of any type, not only a
  view), it changes through a shared reference, so no shared reference to it
  crosses to another thread. A view that gives exclusive access is
  moved, never copied, and a field of a view that is itself a view is a place of
  its own, lent like any other.
- **Views the program declares.** `defview` and `defsubscript` make views with
  no `unsafe` in the program: the generated code follows the raw pointers, and
  the code the program writes (a subscript's code before and after its yield)
  is checked as functions of its own. A view may hold a view. A view's drop that
  uses nothing it borrowed is marked `QuietDrop` by the module that declares the
  view (and only that module), so its loans end at its last use; any other
  view keeps them until its scope ends.
- **Trait objects.** A `(dyn Trait)` is an exclusive reference to what it was
  made from: made from `(mut place)` (from a raw pointer only inside `unsafe`),
  lent exclusively wherever it is used, never stored or passed for a type
  parameter. A trait's method that takes what it works on as `(ptr Self)` is
  checked as though that were an exclusive reference, with no `unsafe`, so a raw
  pointer is given to one only inside `unsafe`, and its fields are places behind
  that reference. One a call gives back keeps what the call took lent: `(Own::get-mut
  (mut s))` keeps `s`. An owned trait object is `safe.own`'s `(Own (dyn Trait))`.
  The checker uses Coil's `code-dyn-coercion?` query at the conversion site.
  It sees a raw pointer converted implicitly in an argument or on return,
  including a named pointer and the last expression of a function body.
- **Loads.** `(primitive/load …)` of an owner makes a second owner of the same
  thing, so safe code does not load one: it names a variable to move it, or
  takes it out of a place with `replace!`. Arithmetic on `i128`, `u128` and
  SIMD values is ordinary value computation. A vector load through a raw
  pointer still needs an `unsafe` block that justifies the whole read.
- **Raw fields.** A struct or variant with a field that is itself raw memory is
  built only inside `unsafe`, and such a field is changed only there. So a type
  like `Box` holds the pointer its own code put in it, never one safe code made up.
- **Raw memory.** A raw pointer is plain data anywhere. It is followed only inside
  `(unsafe …)`: a load, a store, a field behind one, a reference made from one, a
  call of an `extern`, a call through a function pointer or a trait object.
- **Library code.** A function of the standard library is called freely unless it
  takes raw memory, which includes slices, arrays and anything holding a pointer
  (so `ArrayList` and `HashMap`). Those calls need `unsafe`. Safe code meets a
  slice only as a string literal, or a parameter given one, which lives as long
  as the program and never changes: it reads one through `size`, `nth` and `(for
  (ref x) s …)`, which check every index (Coil's own `get` does only under
  `--debug-checks`), and prints it. Safe code cannot free one, so none it holds
  goes stale. A method of a trait declared in checked code is checked
  code wherever it is implemented, since Coil's own modules cannot name such a
  trait. The code `print`, `println`, `panic`, `unreachable` and `assert` expand
  to is trusted; raw memory the program made must not be handed to it.
- **Anything else is refused.** A form the rules do not cover (`defer`, a
  destructuring `let`, an array literal, a primitive not listed as safe) is an
  error outside `unsafe`.

Inside `(unsafe …)` every rule about loans still applies. Only the raw
operations are allowed.

## Using the library

For an application next to a checkout of this repository, put this in
`Coil.toml` and run `coil build`. The library is a source dependency.

```toml
[package]
name = "reader"
entry = "src/main.coil"

[dependencies]
safe = { path = "../safe-coil" }

[metaprograms]
use = ["safe.strict"]
```

This `src/main.coil` reads stdin and prints the first line's byte length,
excluding the newline. A failed read returns status 1.

```coil
(module reader.main)
(import "safe.str" :use [Str])
(import "safe.io" :as io)
(import "safe.mem" :as mem)

(defn main [] (-> i64)
  (match (io/read-all (Str::from "-"))
    (None [] 1)
    (Some [s]
          (println "{}" (mem/find-byte s 0 (Str::len s) #\newline))
          0)))
```

`safe.strict` checks the source location and name of each module that can
vouch. It also keeps buffer representations, native handles and low-level
allocation helpers private to the library. The compiler checks borrowing
and ownership inside the library too. Memory accessed through `unsafe`,
native calls and their implementations remain trusted.

### Buffers and system interfaces

| Module | Public operations |
|---|---|
| [`safe.mem`](src/mem.coil) | Reuse an owned `Str` as a byte buffer. Append, truncate, copy, compare and search half-open ranges. `word`, `u32-at`, `i64-at` and `bytes16` check the entire unaligned read against the initialized length. |
| [`safe.io`](src/io.coil) | Read literal paths with `open-file` and `read-file`. `open-input` and `read-all` also recognize an empty operand or `-` as standard input. File owners close on drop. Use `open-output` and `emit!` for files, or `write!` for an existing descriptor. |
| [`safe.fs`](src/fs.coil) | Open directories, read batches of names or metadata, query a path with `stat!`, open a file relative to a live directory, join paths and resolve absolute paths. |
| [`safe.system`](src/system.coil) | Owned argument and environment strings, clocks, CPU count, input detection and per-descriptor handling of broken pipes. |
| [`safe.process`](src/process.coil) | `run!` and `pipe!` take literal arguments including the program name. `system!` and `shell-pipe!` explicitly invoke a shell. `close!` closes the pipe and returns the child's status. |
| [`safe.terminal`](src/terminal.coil) | Enter raw mode and the alternate screen on a tty. Read individual bytes and sizes. Drop the owner on the opening thread to restore the terminal and signal mask. |
| [`safe.compression`](optional/compression/src/compression.coil) | Optional in-process decoding of gzip, bzip2, xz, LZ4 and Zstandard into an owned `Str`. Check `Decoded.status` before using the data. A damaged stream can produce a partial result. |

The system, filesystem and terminal implementations currently require arm64
macOS. Plain I/O, process execution and byte operations have no codec
dependency. To use compression add this **under `[dependencies]`** in the
same manifest and provide pkg-config entries for `zlib`, `bzip2`, `liblzma`,
`liblz4` and `libzstd`.

```toml
safe-compression = { path = "../safe-coil/optional/compression" }
```

Keep `safe` and `safe-compression` in the same checkout so that `safe.strict`
can recognize the library. See the [install instructions](README.md#install)
for the layout of the two repositories.

The [standalone clients](tests/library) show how to mix line and block
reads, scan a directory, start a child process and handle decoding errors.
`read-block!` and `read-size!` return a byte count, zero at EOF or -1 on
error. The latter keeps complete lines together and can grow past the
requested read size. The bytes returned by `buffered` stay borrowed until
the caller is done with them.

### Collections, ownership and concurrency

| Module | What it gives |
|---|---|
| `safe.core` | `unsafe`; `borrow` and `borrow-mut`, a reference as a value; `replace!`, which swaps an owner out of a place; `move`; `each` and `each-mut`, a loop over a list, a slice or a string; `size` and `nth`, a `(slice T)` read with every index checked; the traits `View`, `QuietDrop`, `SharedView`, `CrossThread` and `OneThread`; the annotations `:safe/borrows` and `:safe/keeps` |
| `safe.alloc` | Where collections get memory. `Heap`, the heap, of no size; `Lease`, any Coil allocator by lease: `Lease::heap`, and `Lease::assume` of a raw `AllocatorLease` inside `unsafe`; `Arena`, an owner that hands out memory by bumping a pointer and gives it all back at once: `Arena::new`, `with-room`, `reset!`, `live`, `reserved`, and `lend`, an `ArenaRef`. The traits `Alloc`, and `InArena`, a collection in an arena, which drops nothing it holds |
| `safe.loop` | `(for [(ref x) xs] …)` and `(for [(mut x) xs] …)` over a safe collection, each element by reference; any other `for` is Coil's |
| `safe.fn` | `(deffn NAME [T…] [PARAM-TYPE…] RESULT)` declares a closure trait; `(lambda NAME [(ref x) (mut y) (z (ref PLACE))…] [params…] body…)` makes a closure of its own type that borrows what it captures, `(lambda-own NAME [x (y VALUE)…] [params…] body…)` one that owns them; `(NAME::run (mut f) args…)` calls either and `(NAME::call-once f args…)` calls one and drops it. `(lambda-once NAME [x (y VALUE)…] [params…] body…)` is a closure called once, `(NAME-once::call-once f args…)`: it owns what it captured and is given it by the call, so its body may end a captured value, a linear one too; one that captured something linear is linear, and called, never dropped. Every closure that owns what it captured is a `NAME-once`, so `[(F NAME-once)] [(f F)]` takes any of them. A trait from another module is used with its `NAME-view` (and `NAME-once`) imported beside it. A function takes a closure as `[(F NAME)] [(f (mut F))]`, so the call is direct, and returns the lambda it ends with as `(-> (some NAME))`. Erased, for keeping or choosing among closures: `(NAME-view-of (mut f))` is a `NAME-view` that borrows `f`; `(NAME-own-of f)` puts an owning closure on the heap as a `NAME-own`; both implement `NAME`. `(spawn (NAME-call-once f))` runs an owning closure on a thread |
| `safe.view` | `(defview NAME [T…] [(field TYPE)…])`, a view whose fields may be references or views: `NAME::new`, `NAME::field`, `NAME::field-mut`. `(defsubscript NAME [T…] [params…] (-> (ref R) or (mut R)) before… (yield PLACE) after…)`: `NAME::open` runs `before` and gives a view of `PLACE`, read with `NAME::get` and `NAME::get-mut`; `after` runs when the view is dropped |
| `safe.box` | `(Box T)`, an owner of one heap value: `Box::new`, `get`, `get-mut`, `into`. `(BoxIn T A)` is one in memory from the allocator A, with the same methods: `BoxIn::new-in [T A] value a` for the heap or a lease, `(BoxIn::in-arena [T] arena value)` for an arena. `(Box T)` is a `(BoxIn T Heap)` and one pointer wide. That pointer is a `(nonnull T)`, so a sum of one empty variant and one holding a box has no tag: `(Option (Box T))` is one pointer, and a tree of boxes is as small as Rust's |
| `safe.own` | `(own Trait value)` makes an `(Own (dyn Trait))`, an owned trait object: a value of any type that implements the trait, on the heap, dropped as its own type drops. `(Own::get-mut (mut o))` lends the `(dyn Trait)` |
| `safe.maybe` | `(Maybe T)` and `(MaybeMut T)`: a reference or nothing, for a lookup's result (Coil keeps references out of `Option`). `Maybe::found`, `Maybe::nothing`, `found?`, `get`; `(if-found [x m] then else)`, `when-found`, `if-found-mut`. It is a view: it keeps what it was found in lent |
| `safe.pool` | `(Pool T)`, a collection that owns its elements, and `(Handle T)`, plain data checked when it is used: `insert!`, `remove!`, `at`, `at-mut`, `live?`, `len`, `handles` |
| `safe.global` | `defglobal`, `with-ref`, `with-mut`: a global lent for a scope, with exclusivity checked when the scope is entered |
| `safe.vec` | `(Vec T)`, a growable list that owns its elements: `push!`, `pop!`, `at`, `at-mut`, `swap!`, `insert!`, `remove!`, `clear!`; `(len v)`, `(get v i)` (a copy, for plain data) and `(set! (mut v) i x)` as for Coil's own collections. A list may hold linear values: what drops none of its elements (`push!`, `pop!`, `at`, `remove!`, …) takes any T, and such a list is ended as `safe.end` says. `(Vec::slice v from to)` is a `(Slice T)`, part of the list lent shared: `len`, `at`, `part`. `(Vec::slice-mut (mut v) from to)` is a `(SliceMut T)`, part of it lent exclusively: `len`, `at`, `at-mut`, `get`, `part`, `part-mut`, and `split`, which gives `(Halves T)`: `left` and `right`, both lent exclusively at once. An index out of range stops the program. `(VecIn T A)` is a list in memory from the allocator A, with the same methods: `VecIn::new-in [T A] a`, `(VecIn::in-arena [T] arena)`. `(Vec T)` holds a `(VecIn T Heap)`. A list takes no memory until something is put in it |
| `safe.str` | `Str`, text that owns its bytes: `Str::from "…"`, `len`, `byte`, `push!`, `push-text!`, `push-int!`, `append!`, `eq?` and `copy`. `parse-i64` reads a signed decimal integer and returns a caller-provided fallback for invalid input or overflow. `Str::slice` is a `(Slice u8)` of its bytes, with `from-slice` and `push-slice!` to copy one. It prints with `{}`. `(str-of "x={} y={}" x y)` is a new `Str` formatted as `println` formats, and `(str-push! (mut s) "…" args…)` adds to one |
| `safe.map` | `(Map K V)`, a hash table that owns its keys and values; K needs `Hash` and `Eq`: `insert!` (which gives back the value it replaces), `remove!`, `has?`, `at`, `at-mut`, `len`; `(each-entry [key value table] …)` walks it, as `first`/`next`/`key-at`/`value-at` do by hand. Its values may be linear: a table of them is ended as `safe.end` says, the keys dropped with their pairs |
| `safe.end` | `(end-each c (mut f))` gives each element of a list, each value of a table or what is left in a queue to an `(Ends T)` closure and ends the collection. `(end-empty c)` ends a collection emptied by hand and stops the program if it still holds elements. Both work on collections implementing `Ending`. This module re-exports that trait from `safe.ending`, which you can import on its own without loading closure support. |
| `safe.par` | `(par (f a…) (g b…))`: two calls at once, on two threads |
| `safe.thread` | `(spawn (f a…))` starts a thread and gives a `(Task R)`: `Task::join`, `Task::detach`. A task of a linear result is linear: joined, never detached or dropped. `(spawn-do (f a…))` starts a function that returns nothing and gives a `(Task Done)` |
| `safe.sync` | `(Arc T)`, an owner with many holders; `(Mutex T)` and `with-lock`; `(RwLock T)`, read by many or written by one: `read`, `write`; `Condvar`: `Guard::wait`, `notify-one`, `notify-all`; `(Channel T)`, a queue between threads: `send!`, `recv`, `close!`, `clone`. A queue of linear values sends with `offer!`, which gives a value back when the queue is closed rather than drop it, and is ended as `safe.end` says |
| `safe.local` | `(deflocal NAME TYPE INIT)`, a value each thread has its own of; `with-local` and `with-local-ref` lend this thread's |

`Vec`, `Str`, `Box`, `Map` and `Arc` implement `Clone` (element by element, or for
`Arc` another holder), so `(derive Clone T)` works on a type built from them.

A stale handle, an index out of range, a key a `Map` does not hold, a lock asked
for by the thread that holds it, and a global or a thread-local entered while it
is already lent stop the program with a message. They are the checks made at
run time.

The raw `room` and `release` functions previously in `safe.mem` were
internal allocation helpers. The library now uses `safe.alloc` for those
operations and `safe.strict` keeps them private.

Collections support zero-sized elements such as a struct with no fields.
Each has an address and requires no storage.

### Loops

```coil
(each [x v] (set! sum (+ sum (primitive/load x))))       ; x is a reference to each element
(each-mut [x v] (set! x (* 2 (primitive/load x))))       ; x is an exclusive reference
(each-entry [name age ages] (println "{} {}" name (primitive/load age)))
```

`each` works on a `Vec`, a `Slice`, a `SliceMut` and a `Str` (its bytes);
`each-mut` on a `Vec` and a `SliceMut`. The collection is lent for the whole of
each turn, so the body cannot add to it or take from it. With `safe.loop`,
`(for [(ref x) v] …)` and `(for [(mut x) v] …)` are the same loops written as Coil's
`for`.

### Closures

```coil
(deffn Bump [(mut i64)] void)           ; a closure trait: takes (mut i64), gives nothing

(defn twice [(F Bump)] [(x (mut i64)) (f (mut F))] (-> void)
  (Bump::run (mut f) (mut x))           ; a direct call of f's own `run`
  (Bump::run (mut f) (mut x)))

(let [(mut total) 0
      step 10
      (mut x) 1
      (mut f) (lambda Bump [(mut total) (ref step)] [v]
                (set! total (+ total v))
                (set! v (+ v step)))]
  (twice (mut x) (mut f))
  (println "{} {}" total x))            ; 12 21: total and step are free again once f is done
```

Inside the body, `total` is an exclusive reference and `step` a shared one; the
closure keeps `total` lent exclusively and `step` shared until its last use.
`lambda-own` captures by moving: `(lambda-own Count [n] [] (set! n (+ n 1)) n)`
is a counter that can be stored or given to `spawn` through `Count-call-once`.
A reusable closure can take an owner out of a capture if it puts an owner
back on every return path. Its next call and its destructor both need the
capture intact. To take it permanently, use `lambda-once`.
A closure gives back a value, never a reference into what it captured.

A function returns the lambda it ends with as the lambda's own type when it
says `(some TRAIT)`, so what it returns is called directly and nothing is
erased:

```coil
(deffn Add [] [i64] i64)

(defn adder [(n i64)] (-> (some Add))
  (lambda-own Add [n] [x] (+ x n)))

(defn adder-of [(n (ref i64))] (-> (some Add))
  (lambda Add [(m (ref n))] [x] (+ x m)))   ; keeps the caller's n lent while it is used
```

The function ends with a lambda of TRAIT, last in its body or in a `let` or `do`
there; one that ends with anything else, or with a lambda of another trait, is
refused by `safe.fn`. What the lambda borrows is a loan of what the call was
given, as for any view a function returns, and a lambda that borrows a local of
the function would outlive it. A function that returns one of several lambdas
returns it erased, as a `Count-own`.

`lambda` leaves a marker that `safe.fn`'s transform replaces, once the compiler
has typed what the lambda captures, with the lambda's type and its
construction: the struct of captures and its impl of the trait are written in
the program's module, where the lambda is, so the checker checks the body
there and a diagnostic about it points at the lambda. For a reusable owning
closure, the body is an inline function with one exclusive parameter per
capture. Coil checks restoration just as it does for a hand-written function.
The generated functions and impls keep the bounds on captured type parameters.
A `(some TRAIT)` result
is the erased `TRAIT-view` until then, so the definition checks and the
lambda's captures can be typed, and the lambda's type once it is made.

### Views and subscripts

```coil
(defsubscript Clamped [(x (mut i64)) (hi i64)] (-> (mut i64))
  (yield x)
  (when (> x hi) (set! x hi)))           ; runs when the view is dropped

(let [(mut v) 3]
  (let [(mut c) (Clamped::open (mut v) 10)]
    (set! (Clamped::get-mut (mut c)) 50))
  v)                                     ; 10
```

### Moving parts out

Coil lets a field be moved out of a struct, and what a `(mut T)` parameter
refers to be moved out until the function gives it back; `(out T)` parameters
fill a place that holds nothing, such as a variable made with `(uninit [T])`.
The compiler tracks which parts are gone (see the Coil language guide); the
checker's loans work on the same places.

An owner, or a part of one, may be moved on some ways through an `if`, a
`match` or a loop's exits and not on others: after they meet it counts as moved,
and on the ways that kept it Coil still drops it, at the end of its scope or when
`set!` replaces it, by a flag set at run time (Rust's drop flags).
An `(out T)` call skips that drop. Its destination must be empty on every
path to the call. A local borrow of a live owner still points to a live value.

### Arenas

```coil
(defsum Expr
  (Num [(n i64)])
  (Add [(a (BoxIn Expr ArenaRef)) (b (BoxIn Expr ArenaRef))]))
(impl View Expr)                        ; a tree in an arena borrows the arena

(defn num [(ar (ref Arena)) (n i64)] (-> (BoxIn Expr ArenaRef))
  (BoxIn::in-arena [Expr] ar (Num n)))

(let [(mut ar) (Arena::new)]
  (let [e (Add :a (num ar 1) :b (num ar 2))]
    (println "{}" (eval e)))            ; the tree is alive: ar cannot be reset here
  (Arena::reset! (mut ar)))             ; everything it was made of, given back at once
```

What is in an arena is never dropped, so it owns nothing elsewhere: a node
holds numbers, references and other boxes in the arena, never a heap `Box` or a
`Str`, and the checker refuses one that does. Giving the arena back is then all
a tree costs. A tree in an arena is a view, so its type is marked `View`, and a function
that builds one from the arena and something else it is given says which it
borrows from: `examples/arena.coil`'s parser takes the arena and the parser's
state and says `:safe/borrows "ar"`.

### Linear values

```coil
(defstruct Tx [(conn i64) (amount i64)])
(impl Drop Tx (drop [(self (mut Tx))] (-> void) 0))
(impl Linear Tx)                          ; never dropped implicitly

(defn commit [(t Tx)] (-> i64)
  (let [n (.amount t)] (destroy t) n))    ; destroy: the one place a Tx ends

(let [t (open 1)]
  (debit (mut t) 5)
  (commit t))                             ; leave this out and the checker refuses
```

A linear value is one obligation. It ends by `destroy`, by being taken apart
(every field moved out of a linear struct that has no drop of its own), or by
going to something that ends it. Dropping it any other way is refused: at the end
of a scope, by a `set!` over it, thrown away as a statement, left behind by a
`break` or a return, or moved on only some of the ways that reach a join. What
holds one is linear too: an `Option`, a struct with such a field, a collection
of them. Named destructors, a `commit` and a `rollback` say, are functions that
end in `destroy`. A closure called once, `(lambda-once Undo [t] [] (rollback
t))`, owns what it captured and is given it by its call, so it may end it; one
that captured something linear is linear itself. A linear type is an owner, so one made of plain data has a drop
of its own (Coil would copy it otherwise), and only its own module may say it
is linear. These are Mojo's explicitly destroyed types (`@explicit_destroy`).
A type may say how one of it is ended, `(defstruct Thread :safe/ends "call
`join` or `detach`" […])`, and the checker says so where one is dropped, as
Mojo's `not Deinitable else "…"` does; for what holds one, it names the value
held.

Generics follow Mojo too: every type parameter may stand for a linear type, and
a generic whose body drops a T says `[(T Droppable)]`. That is Mojo's
`ImplicitlyDestructible`, and no linear type is given to such a T.
`(defn keep [T] [(x T)] (-> T) x)` takes a `Tx`, and
`(defn toss [(T Droppable)] [(x T)] (-> i64) 0)` does not. A collection holds
linear values too: what of it drops no element takes any T (`Vec`'s `push!` and
`pop!`, `Map`'s `insert!`, which gives back the value it replaces, `Channel`'s
`offer!` and `recv`, `Task`'s `join`), and only its drop, `clear!`, `set!`,
`send!` and `detach` say `Droppable`. A collection of linear values is linear,
and is ended by `safe.end`: `end-each` gives every element to a closure that
ends it, as Vale's `drop_into` does, and `end-empty` ends one emptied by hand.
An allocator parameter `(A Alloc)` is droppable without saying it: only
`safe.alloc` implements `Alloc`, and none of its allocators is linear.

The checker looks at generic bodies before substitution. Taking a field of
type `T` out of a wrapper moves that field. Reading a different field of a
temporary wrapper can leave a live `T` behind. A generic replacement can
return the old value and refill the empty place. Overwriting a live value
requires a bound that permits the drop, such as `Droppable` or `Copy`.
An `out` call requires an empty destination for an owner even when the
function is never instantiated.

`examples/linear.coil` is Mojo's examples, written in safe Coil: from Mojo's
manual a transaction committed or rolled back, generic code that passes a
linear value through or hands it to a destructor closure, and a tally whose
destructor moves its counters out; from Evan Ovadia's talk on linear types in
Vale and Mojo, a thread that must be joined or detached (and a list of them,
ended by joining each), a promise that must be kept and the future it fills
(here a transaction promised from another thread), a task whose result is a
transaction, joined, never dropped, and a list of entities whose two handles
keep a location map (a `Map` of handles) and a faction map in step:
`remove` takes both, so an entity leaves both maps or neither. The programs
in `tests/cases/bad_mojo_*.coil` exercise these obligations. The checker
uses the hints on the types to suggest how to consume the values.

```text
error[S0601]: linear value `t` of type `Thread` must be consumed before leaving scope
   --> tests/cases/bad_mojo_thread_forgotten.coil:12:9
   |
12 |   (let [t (start 3)]
   |         ^
   |
   = help: call `join` or `detach`
error[S0601]: linear value `threads` of type `(Vec Thread)` must be consumed before leaving scope
   --> tests/cases/bad_mojo_threads_dropped.coil:13:14
   |
13 |   (let [(mut threads) (Vec::new [Thread])]
   |              ^^^^^^^
   |
   = help: for each `Thread` in `threads`, call `join` or `detach`
error[S0601]: linear value `p` of type `(Promise i64)` must be consumed before leaving scope
   --> tests/cases/bad_mojo_promise_broken.coil:14:17
   |
14 | (defn compute [(p (Promise i64)) (n i64)] (-> i64)
   |                 ^
   |
   = help: keep it with `set-value`
```

Where a value is dropped is the compiler's answer: the checker asks
`meta/drops-in`, which reports every drop ownership elaboration inserts, and a
generic's with its type parameters abstract. The checker does not redo that
analysis. Through a bound, a value given by value to a trait method may be taken
by the impl or borrowed by it; the compiler marks such a drop, and the checker
lets it stand for a linear value because an impl for a type that may be linear
must take by value what its trait takes by value. `par`'s other thread drops
what its call returns, so that call returns nothing linear.

### Owned trait objects

```coil
(deftrait Shape [Self] (area [(self (ptr Self))] (-> i64)))
(let [(mut shapes) (Vec::new [(Own (dyn Shape))])]
  (Vec::push! (mut shapes) (own Shape (Square :side 3)))
  (Vec::push! (mut shapes) (own Shape (Rect :w 2 :h 5)))
  (for [(mut s) shapes] (println "{}" (area (Own::get-mut (mut s))))))
```

An `Own` keeps no `(dyn Trait)` in it: `get-mut` makes one each time, lent
exclusively from the `Own`, so the `Own` is not moved, dropped or used again while
it is in use.

## Cost

The checker costs nothing at run time: it runs while the program compiles and
adds no code. A program's machine code is the same with `--use safe.check` and
without it. The library costs what its run-time checks cost. `bench/` times the
common operations over a million elements, 200 times, built with `--release`
(Apple M-series):

| Operation | Safe Coil | Plain Coil (raw slices and pointers) |
|---|---|---|
| `(get v i)` | 18 ms | 18 ms |
| `(for [(ref x) v] …)` | 17 ms | 121 ms (Coil's own slice `for`) |
| element through a `Box` | 77 ms | 79 ms |
| element through a `Pool` handle | 186 ms | 19 ms (an array index) |
| a closure called per element | 18 ms | 19 ms (a direct call) |
| a closure given to a generic `fold` | 18 ms | 18 ms (a function pointer) |
| the closure erased, to a `fold` that is not inlined | 182 ms | 19 ms (a function pointer the optimizer still follows) |
| a list of 10,000 nodes built, summed and freed, 1,000 times: on the heap | 288 ms | 236 ms (malloc and free) |
| the same in an `Arena`, reset each time | 119 ms | 110 ms (a bump allocator) |

A bounds check is a compare and a branch: the failure is a function of its own
that is never inlined, and the accessors are `:inline (Always)`, so the check is
hoisted and the loop vectorized as the raw one is. A `Pool` access checks the
handle's generation as well, and reads a slot three words wide. A closure is a
type of its own, so a function generic over it calls its `run` directly, and the
call is inlined. An erased closure is a call through a function pointer stored
behind a reference, which the optimizer does not follow: plain Coil's pointer,
passed by value, it propagates into the function and inlines there.

An allocation in an arena is the bump of a pointer, inlined: the allocator is a
type parameter, called directly. What is in an arena owns nothing outside it, so
nothing in it is dropped and giving it back is a reset. On the heap, a `Box`'s
drop moves its value out of the cell before dropping it (Coil has no drop in
place), which is what the heap list pays over the plain one.

### Head to head with Rust

`bench/h2h/` holds five programs, each written twice, in safe Coil
(`coil/`) and in safe Rust (`rust/src/bin/`), doing the same work the same way.
Four are from the Computer Language Benchmarks Game; the fifth counts words in a
hash table. `python3 bench/h2h/run.py [RUNS]` builds and times them, and holds
both sides to the same rules:

- **Neither side gives up its guarantees.** The Coil program builds with
  `--use safe.check` and has no `unsafe` in it; the Rust program says
  `#![forbid(unsafe_code)]`. The script refuses to run otherwise. On each side
  the only `unsafe` is in the library (`safe.*` here, `std` there).
- **The same checks at run time.** Both bounds-check every index. Integer
  arithmetic wraps on both (Rust's release default). Neither allows fast-math
  or fused multiply-add, so the float programs compute the same values. Both
  probe a frame larger than a page, so a deep or large frame hits the guard
  page. A panic aborts on both.
- **The same build.** Rust gets `opt-level = 3`, `lto = "fat"` and
  `codegen-units = 1`, so the whole program is optimized as one module, and
  `panic = "abort"`. Coil gets `--release --single-module` to match. Coil's
  release build splits a program into eight partitions by default, which is
  Rust's `codegen-units = 8` without LTO: a call between partitions is inlined
  only when the callee is small, and that alone made `fannkuch` 1.3 times
  Rust's time.
- **The same answer.** Each pair must print the same bytes, or no time counts.
  The float programs print their result scaled to an integer, so equal means
  equal.
- **The same machine at the same time.** Each Coil run is followed by its Rust
  twin's. The time is the median CPU time (user + system, from `wait4`) the
  program itself used. The median wall time is printed beside it.

On an Apple M-series machine (coil b3972949 with LLVM 23.1; rustc 1.96.0 with
LLVM 22.1.2). Time is the median CPU time of 15 runs, from two runs of the
script. Cycles and instructions are from `/usr/bin/time -l`, which counts only
the program's own:

| Program | What it exercises | Coil/Rust time | cycles | instructions |
|---|---|---|---|---|
| `binary_trees` | allocation and drop through `Box` | 0.96–1.00 | 0.98 | 0.99 |
| `fannkuch` | indexed reads and writes in a `Vec` | 1.02–1.03 | 1.05–1.08 | 1.17 |
| `nbody` | floats in a `Vec` of structs changed in place | 1.07–1.08 | 0.97–1.06 | 1.03 |
| `spectral_norm` | float `Vec`s in nested loops | 0.93–0.97 | 0.92 | 1.40 |
| `word_count` | strings, FNV-1a hashing and a `Map` that owns its keys | 0.95–0.96 | 0.86–0.96 | 0.82 |

Other work shared the machine while these ran, so the times are noisy. The
cycle counts are the steadier measure.

Where Coil is slower, and why:

- **`fannkuch`: Rust knows the lengths.** The flip loop is the same
  instruction for instruction. Rust's inliner pulls `filled` into `main`, so
  it knows each `Vec` holds 10 elements and unrolls the copy and the rotation
  around the flips. LLVM unrolls Coil's `filled` into ten pushes, which leaves
  it too large to inline.
- **`nbody`: within the noise.** Its cycles came out on either side of Rust's.

Measuring these turned up four costs, now fixed:

- **A `Tree` was half again as big as Rust's.** Rust stores `Tree::Leaf` as a
  null `Box`, so a `Tree` is 16 bytes. Coil's sum had a tag of its own and was
  24, which the allocator rounds to 32, so every node took twice the memory
  (35 MB at peak against 19). Coil now has `(nonnull T)`, a pointer that is
  never 0, and a sum of one empty variant and one holding such a pointer uses
  that 0 as its empty variant in place of a tag (Coil `b3972949`). A `Box`
  holds a `(nonnull T)`, so `Tree` is 16 bytes, and the two programs peak at
  19 MB each. Given an explicit tag (`#[repr(C)]`, 24 bytes), the Rust program
  took 15% longer.
- Coil printed an integer by recursing once per digit, with a call through the
  `Writer` for each. It now writes the digits from a stack buffer in one call
  (Coil `f2196ec9`).
- `Str` appended formatted text byte by byte, through a `Vec::push!` that was
  not inlined. `push!` is now inlined, with its growth in a function of its
  own, and `Str` reserves room for a whole write first.
- A bounds check tested `i < 0` and `i >= n` separately. It is now one
  unsigned compare, as Rust's `usize` index is.

What "the same guarantees" does not cover:

- **How the guarantee is established.** Rust's borrow checker is a type system
  with a long record and a soundness proof of its core (RustBelt). `safe.check`
  is checked against the model in `model/` by randomized differential testing
  and mutation testing (see Testing), which finds counterexamples but proves
  nothing.
- **The trusted base.** Rust trusts `std`'s `unsafe` code. Safe Coil trusts the
  `unsafe` in `safe.*`, and also the Coil library functions the checker lets a
  safe program call because they take no raw memory, and the expansions of
  `println` and `panic`.
- **The compilers.** The two sides are optimized by different LLVM versions.
  `Map` is not Rust's `HashMap`: both hash with FNV-1a, but the tables differ.

## Programs

The [command-line tools](bench/blood/README.md) include search, file
discovery, disk usage, JSON filtering and AWK. Their [comparison with
Blood and upstream tools](bench/blood/results/README.md) records the
inputs, output checks and development timings.

`examples/` holds programs written in safe Coil, none with `unsafe` in it. Each runs
clean under `--sanitize=address`:

| Program | What it uses |
|---|---|
| `calc.coil` | Coil's calculator example: a lexer, a recursive-descent parser into a boxed tree, an evaluator |
| `lisp.coil` | a Lisp: a reader, closures over shared environments (`Arc`, `Mutex`, `Map`), errors as results |
| `json.coil` | a JSON parser, printer and path query: a recursive sum of `Vec`s and `Map`s, `Maybe`, `:safe/borrows` |
| `graph.coil` | a generic binary heap, Dijkstra, a topological order, union-find: generics with trait bounds, two-phase borrows |
| `shapes.coil` | a scene of owned trait objects, one a group of others |
| `pipeline.coil` | generic `map`, `filter`, `fold` and sort taking closures; a list of stored rules, each an owning closure |
| `sim.coil` | rabbits and foxes in a `Pool`: entities naming each other by handle, removed while others hold handles |
| `lru.coil` | a least-recently-used cache: a doubly linked list in a `Pool`, linked by handle, and a `Map` of keys to entries |
| `msort.coil` | a parallel merge sort: a slice split into halves sorted on two threads with `par` |
| `vm.coil` | a tiny language compiled to bytecode and run on a stack machine: trees of boxed sums, jumps patched after the fact, a call stack |
| `wordcount.coil` | words counted on four threads into a shared table, through a channel |
| `arena.coil` | a calculator whose syntax trees live in an `Arena`, reset after each line: a recursive sum of boxes in the arena, a parser that says what its trees borrow |

### par

`(par (fill (mut p) (borrow base) (Box::new 10) 2) (count-up (mut n) 1000))`
runs the first call on a new thread and the second on this one, and returns when
both have. An argument is written as the callee takes it: `(mut place)`,
`(borrow place)`, or a value, which is moved or copied to its call. Every
argument of both calls is bound to a name before either starts, so the checker
sees their loans together, as the arguments of one call: nothing lent
exclusively to one call can reach the other. A global's borrow count is atomic.

### Threads

```coil
(defn add-many [(total (Arc (Mutex i64))) (times i64)] (-> i64)
  (for [i (range 0 times)]
    (with-lock (Arc::get total) n
      (set! n (+ n 1))))
  0)

(let [total (Arc::new (Mutex::new 0))
      a (spawn (add-many (Arc::clone total) 20000))
      b (spawn (add-many (Arc::clone total) 20000))]
  (Task::join a)
  (Task::join b)
  (with-lock (Arc::get total) n (println "{}" n)))      ; 40000
```

To return a number or a flag from a lock, read it inside the guard's
lifetime. For example, `(with-lock m n (primitive/load n))` returns the
number. Ending the body with just `n` would hand its consumer a reference
and release the lock before the consumer reads it. The checker rejects
that later read, including when a `let` binding would copy the number.

`(spawn (f a b))` runs `(f a b)` on a new thread. The thread owns what it is
given: `f` takes every argument by value, so each is moved or copied to the
thread and no reference crosses. The thread calls `f` through a pointer, so `f`
may be a method, `Type::method`, such as a closure's `call-once`. Coil itself refuses a reference where a value
is asked for, and the checker refuses a view. `Task::join` waits for what `f`
returns and hands it back. A function that returns nothing is started with
`spawn-do`. A task that is dropped waits for its thread; `Task::detach` lets the
thread run on.

What threads share is one of these, and each keeps the rule that a place is
changed only by whoever has it exclusively:

- an `(Arc T)` lends its value shared only, to every holder;
- a `(Mutex T)` gives one thread at a time an exclusive reference, for the body
  of `with-lock`. The held lock is a view: the mutex stays lent to it, and the
  reference cannot leave the body. `(Guard::wait (mut guard) condvar)` gives the
  lock up while it sleeps; the guard is lent exclusively to the call, so no
  reference to the value is kept across the wait;
- an `(RwLock T)` gives many threads a shared reference at once (`read`), or
  one an exclusive reference (`write`). Both results are views;
- a `(Channel T)` moves a value from the sender to the receiver;
- a global, as before, is lent for a scope and checked when entered.

A thread-local (`safe.local`) is shared with nobody: `(NAME)` is a view of this
thread's value, so it cannot be stored or sent, and the value is dropped when
its thread ends.

So every type is safe to send and safe to share, with no marker traits. This
holds because safe code has no way to change memory through a shared
reference. Code inside `unsafe` that does so must do it atomically or under a
lock, as `safe.sync` and `safe.global` do.

`examples/wordcount.coil` counts words on four threads into one shared `Map`.

## Testing

```sh
python3 tests/run.py            # hand-written Coil cases: ok_* must pass, bad_* must be refused by the checker, no_* by the compiler
python3 tests/diagnostics.py    # source ranges, suggested fixes, JSON and macro errors
python3 tests/runtime.py        # run checked programs in release and sanitizer builds
python3 tests/library.py        # independent application builds and checked failure paths
python3 tests/library.py --compression  # include the five codecs (also needs lz4 and zstd commands)
python3 tests/diff.py 4000 7    # the checker against the model, on N random programs from a seed
python3 tests/teeth.py          # each checker rule weakened in turn: diff.py must notice
```

`tests/diff.py` translates the model's hand-written cases and N random
programs through `model/to-coil.rkt`. It fails on compiler crashes, on a
compiler refusal of a translated hand-written case that the model accepts,
and on a checker acceptance that the model rejects under both languages'
rules. The report separates compiler refusals from checker refusals and
counts the different rules for reborrows and closure kinds described below.

`tests/teeth.py` changes one rule at a time in a private copy. The
hand-written or differential tests catch all 52 weakenings by finding a
program wrongly accepted. A separate mutation removes the diagnostic at a
`par` call. The generated worker still rejects the dropped linear result,
so that test requires both diagnostics on the unmodified checker.

With [Coil f76ab4678c2f](https://github.com/jimmyhmiller/coil/commit/f76ab4678c2f),
`python3 tests/diff.py 4000 7` tested 265 hand-written model cases and 4,000
random programs. The translator wrote 3,458 as Coil and set aside 807 that it
couldn't express. The compiler refused 1,088 programs, all of which the model
also rejected. The checker saw the remaining 2,370.

| Model | Checker | Programs |
| --- | --- | ---: |
| Accept | Accept | 1,415 |
| Reject | Reject | 937 |
| Accept | Reject | 18 |
| Reject | Accept | 0 |

All four previously missed valid programs involving trait objects and
closures compile. The compiler rejects the program that tried to initialize
a live owner through an `out` parameter. Both test runners report compiler
crashes separately from normal refusals. The differences below explain
why the checker can reject programs accepted by the model.

`tests/run.py` has 228 hand-written cases. `tests/runtime.py` checks output and
exit status for trait objects, closures, literals, locks and map collisions. It also
compares each example's release output with its output under the address and
undefined behavior sanitizers. Programs that use the concurrency libraries run
under the thread sanitizer too.

### Where Coil and the model differ

Found by the differential run:

- **Coil reborrows exclusive references.** The model moves one when it is
  named, and refuses a later use. Coil lends through it again each time, and the
  checker holds that loan, so it accepts some programs the model refuses for
  that reason alone. `diff.py` counts them apart (`reborrow`) only when
  the model accepts with the loan held for its full lifetime. Overlapping
  exclusive accesses and use of a moved owning closure still fail.

- **A box and its contents can move separately.** The translation puts
  the box in a `ModelCell` field. Taking the contents moves the field,
  leaving a place that can be refilled. Taking the whole cell consumes
  it. A move through an exclusive parameter reads its referent by move.
  Discarding a shared closure leaves it callable.

- **The compiler's move rule is stricter.** An `if` or `match` whose branches do
  not move the same owners is refused by the compiler; the model treats the owner
  as moved afterwards.
- **A discarded name is not a move.** The model moves an owner that is named and
  thrown away; Coil leaves it alone. The translation writes `(move x)`.
- **A view's references are read through functions.** The model's view is a
  struct of references. Coil refuses a reference in a struct, so the Coil form
  is a struct of raw pointers marked `View`, with a function for each field
  that lends what it points at. The checker ties what such a function returns
  to the view it was given. The model knows the reference came from what the
  view was made from, so it lets that reference outlive the view, and treats two
  fields of one view as two places. The checker refuses both.

- **A closure has one kind.** The model copies a closure that captured only
  shared references, and so will not take one that captured something
  exclusively where such a closure is asked for. Coil never copies a closure and
  runs one only through an exclusive reference to it, so it takes either. The
  checker may accept a program the model refuses for that alone; `diff.py`
  counts them apart (`closure-kind`).
- **A closure is erased where the model's type is structural.** The model's
  closures have a type of their parameters and result; a Coil lambda has its
  own. The translation binds each lambda a `let` makes to a name of its own and
  erases it there, `(F-view-of (mut lambda))`, so every closure has the one type
  the model gives it; a lambda made anywhere else has no name to be erased from,
  and the program is not written as Coil. Closures given to generic functions
  are tested by the hand-written cases.
- **A view is moved by a drop, or by what it holds.** Coil moves a view that
  gives exclusive access only if its type has a `Drop` or holds an owner. The
  translation gives one that holds only references an empty `Drop`; one that
  holds a box in an arena is moved already, as the box is, and gets none, so it
  may be put in an arena as the model lets it. What is put in an arena is never
  dropped, so the checker lets in no type with a drop of its own.
- **`par` takes a view only by reference, and only one that may cross
  threads.** The model lets a view be an argument of a `par` call. `safe.par`
  passes each argument through a type parameter, which the checker never lets a
  view be, except that its own expansion may hand its helpers `(mut v)` or
  `(borrow v)` for a view whose module says it is `CrossThread` (`Slice`,
  `SliceMut`, `Halves`; not a held lock).
- **`par` shares no arena.** The model lets one side of a `par` hold an arena
  shared when the other side does not reach it. The checker, as Rust does with
  `Sync`, hands the other thread no shared reference to anything that reaches an
  arena at all; lending it there exclusively is the way to give a thread its own.
- **A shared match on a plain-data payload reads a copy.** Coil copies such a
  payload into the arm, so the Coil form lends the copy. The checker refuses a
  reference to it that leaves the arm; the model lets a reference to the
  payload itself leave.

Model programs Coil cannot express, which `diff.py` skips: `match-mut` on a
plain-data payload (a write would change the copy), an exclusive reference
read out of a view's field as a value, and a reference local given another
reference (the model's `set-ref` gives one, as it gives a view local another
view; Coil's `set!` on a reference writes through it), and a closure called
once passed to a function or stored (Coil writes it as the lambda's own value,
held where it is made, which has no type to declare; hand-written cases test a
generic taking one).

## The model

A small language with everything the rules are about:

| In the model | Stands for |
|---|---|
| `(box σ)` | an owner: a heap allocation freed when its owner leaves scope |
| `(ref σ)`, `(mut σ)` | shared and exclusive references: a local, an argument or a result, never stored |
| `(view V)` | a struct with reference fields (a slice, an iterator): treated as a reference. A view may hold a view, and may name a function its drop runs (a lock, a subscript's code after its yield), which keeps its loans until its scope ends |
| `(lam ([x τ e] …) params τ body)`, `(fnb k (τ…) τ)` | a closure that borrows what it captures: a view of those loans, exclusive when it captured something exclusively; `(apply f args…)` calls it |
| `(lamo ([x σ e] …) params τ body)`, `(fno (τ…) τ)` | a closure that owns what it captured: storable; `(spawn-fn f)` runs one on a thread |
| `(lam1 ([x σ e] …) params τ body)`, `(apply1 e e…)`, `(fn1 l (τ…) τ)` | a closure called once: it owns what it captured, which the call is given, so its body may end it. `l` is `lin` when it captured something linear (then it is linear), `cp` when all it captured is plain data (then it is copied), else `aff` |
| `(: x a)` moved, `(set! (: x a) v)` | parts moved out of a variable, or out of what an exclusive parameter refers to, and given back |
| `(out σ)`, `(out p)`, `(uninit σ)` | a parameter that fills a place holding nothing; a variable made with nothing in it |
| `(return e τ)` | leaving a function early |
| `struct`, `sum`, `match`, `match-ref`, `match-mut` | structs with separately lent fields; sums whose payload reference keeps the variant in place |
| `(pool σ)`, `(handle σ)`, `(at p h)` | a collection that owns its elements, and plain-data handles checked when used |
| `arena`, `(arena-new)`, `(abox p e)`, `(abox α)`, `(reset! p)` | an arena, an owner; a box in the arena at `p`, second-class, which holds a shared loan on the arena and, when it holds a view, that view's loans, and holds only what owns nothing (the machine never drops it); giving everything in an arena back at once, which needs it exclusively. A view may hold boxes in an arena, so a tree can be built there. Two calls at once may not both reach one arena |
| type parameters | generics: a parameter may be an owner and can never be a reference |
| `while`, `break` | loops; what is moved before a break is moved after the loop |
| `(with ref g x …)`, `(with mut g x …)` | a global, lent for a scope, with exclusivity checked on entry |
| `(par (call …) (call …))` | two calls running at once |
| `(spawn (call …))`, `(join e)`, `(task σ)` | a call on a thread that runs on; the task is an owner, and no argument is a reference |
| `(unsafe …)`, `(ptr σ)`, `addr`, `load`, `store`, `alloc`, `free` | raw memory: a raw pointer is plain data anywhere and is followed only inside `unsafe` |

Taking an address requires a shared borrow of the place, just as the Coil
translation casts a shared borrow to a raw pointer. A moved field or a live
exclusive loan can prevent that borrow. The pointer carries no loan after
the cast.

Writing a pool element requires the pool itself to be available. After moving
a pool out of a field, you can put a pool back in the field. Writing through
a handle first would have to read the missing pool.

| File | What it is |
|---|---|
| `model/rules.rkt` | The rules, as a Redex judgment: `(chk Σ Γ Λ e τ L Γ′)` |
| `model/machine.rkt` | What a program does. It knows no types and no loans |
| `model/cases.rkt` | Hand-written programs the rules must accept or reject |
| `model/search.rkt` | Random programs, looking for one the rules accept that goes wrong |
| `model/to-coil.rkt`, `model/diff.rkt` | A model program as Coil, for `tests/diff.py` |

The machine is **stuck** on what the rules exist to rule out: a read or write of
dead memory, a read of a moved value, a double free, a reference into a variant
or pool element that is gone, and a data race between the two sides of a `par`.
It **panics**, which is a defined stop, on the two checks made at run time: a
stale handle, and a global entered while it is already lent.

The property: a program the rules accept, with no `unsafe` in it, is never stuck
and frees everything it allocated.

```sh
raco pkg install --auto redex-lib   # once
racket model/cases.rkt
racket model/search.rkt             # 20000 programs
racket model/search.rkt 100000 7    # N programs from a seed
racket model/search.rkt teeth       # each rule weakened in turn: the search must find a failure
racket model/search.rkt teeth 20000 no-union par-split   # only those weakenings
```

`teeth` is the check on the search itself. `rules.rkt` lists 52 ways to weaken
one rule (`mutants`), and the machine can drop its run-time check on globals.
`teeth` fails unless a hand-written case or the search finds a program that goes
wrong under each one.
The programs a seed gives depend on the rules, because a function body the
rules refuse is generated again, so `teeth` looks through four seeds before it
says a weakening was not found.

Four seeds of 20000 programs find no counterexample under the rules as they
are. All 53 weakenings are found at 5000 programs a seed. Two (an argument's
loans not alive while later arguments run, a later branch's loans forgotten) are
found only by a hand-written case that goes wrong when run: the search never
writes a place inside an argument, and since it learned arenas it no longer
builds, even in 20000 programs a seed, the branches the second needs.

## What the rules are stricter about than they need to be

These are sound and simple. The model should be relaxed first, then the checker.

- A returned reference borrows from every argument the call took by reference.
- Every element of a pool is one place: two elements cannot be lent exclusively at once.
- An owner is moved out of a field or out of what an exclusive *parameter* refers
  to, never through any other reference (a `with` of a global, a `let` bound to
  one): only a function's exits check that what was moved out is given back.
  `replace!` swaps an owner out of anywhere.
- A closure that captured only shared references is still moved, never copied,
  in Coil (the model copies one).
- A reference that is thrown away still may not outlive what it refers to.

## What is left out

- Coil's own arrays, and slices other than read: an array literal needs
  `unsafe`, and so do `ArrayList` and `HashMap`; `Vec`, `Slice`, `SliceMut`, `Map`
  and `Str` are the safe collections. A `(slice T)` is read with `size`, `nth`
  and `for`.
- Coil's `for` over a `Vec` or a `Map`. Its iterator protocol hands each element
  out as a value of a type parameter, which a reference can never be; `each`,
  `each-mut` and `each-entry` are the loops.
- A thread that holds a read lock and asks to write the same `RwLock` waits for
  ever. That is a hang, not a memory error.
- Function pointers: `fnptr-of` and a call through one stay `unsafe`-only. A
  closure with no captures (`lambda-own` with an empty capture list) is the
  safe function value.
- A closure that returns a reference: as in Hylo, a closure gives back a value.
- What is inside `unsafe`: the rules say which operations need it and that the
  other rules still hold there, and make no claim about a program that uses it.
