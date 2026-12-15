# Safe Coil

> **Experimental.** Safe Coil is a work in progress. If you find a program that passes the checker and does something memory unsafe, please [file an issue](https://github.com/jimmyhmiller/safe-coil/issues).

[Coil](https://github.com/jimmyhmiller/coil) is a memory unsafe language. So how much of the compiler do you have to change to give it a borrow checker?

As it turns out, you can write one as a library. Safe Coil is a metaprogram written in Coil. It checks ownership and borrowing at compile time and comes with vectors, hash maps, strings and threads you can use with the checker turned on.

Here's a little example. Pay attention to the order of the `println` and the second `push!`.

```clojure
(module sketch.main)
(import "safe.vec" :use [Vec])

(defstruct Point [(x i64) (y i64)])

(defn main [] (-> i64)
  (let [(mut points) (Vec::new [Point])]
    (Vec::push! (mut points) (Point :x 3 :y 4))
    (let [p (Vec::at points 0)]
      (println "({}, {})" (.x p) (.y p))
      (Vec::push! (mut points) (Point :x 5 :y 6))
      0)))
```

As written, this prints `(3, 4)`. Move the second `push!` above the `println` and `coil check` points right at `(mut points)`.

```text
error[S0001]: cannot borrow `points` mutably while `p` holds a shared borrow
   --> src/main.coil:10:19
   |
 9 |     (let [p (Vec::at points 0)]
   |             ------------------ `p` borrows `points` here
10 |       (Vec::push! (mut points) (Point :x 5 :y 6))
   |                   ^^^^^^^^^^^^ `points` is borrowed mutably here
11 |       (println "({}, {})" (.x p) (.y p))
   |                               - `p` is used again here
   |
   = help: move `Vec::push!` after the last use of `p`
```

`p` is a reference to a point *inside* the vector. Adding a point might mean allocating a bigger buffer, moving all the points over and freeing the old one. Where does `p` point now?

In the first version we're done with `p` by the time we push. Safe Coil can see that, so we don't even have to move the push outside the `let`. The vector owns its buffer and frees it when it goes out of scope.

## Install

Start with a [recent build of Coil](https://github.com/jimmyhmiller/meta-meta-coil/blob/main/docs/toolchain.md). The checker uses compiler APIs added after the 0.1.0 release. If you've already cloned `meta-meta-coil` for Live Coil, skip the first line and clone `safe-coil` beside it.

```sh
git clone https://github.com/jimmyhmiller/meta-meta-coil.git
git clone https://github.com/jimmyhmiller/safe-coil.git
cd safe-coil
coil run examples/points.coil --use safe.strict
```

Try swapping the two lines in [points.coil](examples/points.coil) and run the last command again.

## Using the library

Importing `safe.vec` gives you a vector. Adding `safe.strict` to `[metaprograms]` turns on checking for every build of your project.

For instance, if your project is in a directory called `sketch` next to `safe-coil`, put the original example in `sketch/src/main.coil` and this in `sketch/Coil.toml`.

```toml
[package]
name = "sketch"
entry = "src/main.coil"

[dependencies]
safe = { path = "../safe-coil" }

[metaprograms]
use = ["safe.strict"]
```

Now `coil check` and `coil run` in `sketch` both run the checker. In an existing project, add the dependency and the metaprogram to the sections you already have. Keep `meta-meta-coil` next to `safe-coil`. It supplies the code for composing metaprograms.

Use `safe.strict` for applications. Only designated modules in Safe Coil can use `unsafe`. If you're writing a library that needs raw memory, `safe.check` lets you use explicit `(unsafe …)` blocks in your own modules. You're responsible for the safety of that code.

For an editor or coding agent, run `coil check --lint-param safe.diagnostics=json`. Safe Coil writes one [JSON record](REFERENCE.md#diagnostics) per error to stdout. You still see the source and the suggested fix on stderr.

## Linear types

What if you want the compiler to tell you that you forgot to use something? Say every ticket has to be redeemed. Try replacing `sketch/src/main.coil` with this program.

```clojure
(module sketch.main)
(import "safe.core" :use [Linear destroy])

(defstruct Ticket :safe/ends "call redeem" [(number i64)])
(impl Drop Ticket (drop [(t (mut Ticket))] (-> void) 0))
(impl Linear Ticket)

(defn redeem [(ticket Ticket)] (-> i64)
  (let [n (.number ticket)]
    (destroy ticket)
    n))

(defn main [] (-> i64)
  (let [ticket (Ticket :number 42)]
    (println "Admit one, ticket {}" (redeem ticket))
    0))
```

Change `(redeem ticket)` to `(.number ticket)`. You'd print the same number, but now the ticket would go out of scope without being redeemed. Safe Coil refuses to compile it.

```text
error[S0601]: linear value `ticket` of type `Ticket` must be consumed before leaving scope
   --> src/main.coil:14:9
   |
14 |   (let [ticket (Ticket :number 42)]
   |         ^^^^^^
   |
   = help: call redeem
```

`Drop` makes the ticket an owner. `Linear` means you have to consume it explicitly. Passing it to another function passes along that obligation. Here `redeem` ends it by calling `destroy`. The words `call redeem` come from `:safe/ends`. That's a hint you can give callers of your library. The checker enforces consumption, so calling `destroy` directly would also work.

See [linear.coil](examples/linear.coil) for transactions, threads you have to join or detach, and collections of linear values.

## More examples

- [Shapes](examples/shapes.coil) uses trait objects and a vector of shapes.
- [A Lisp interpreter](examples/lisp.coil) has closures that share an environment.
- [Parallel merge sort](examples/msort.coil) lends each half of a slice to a different thread.
- [Buffered I/O](tests/library/buffers.coil) mixes line and block reads from the same file.
- [Safe Coil with Live Coil](https://github.com/jimmyhmiller/meta-meta-coil/tree/main/examples/live-safe) checks each edit before changing a running program.

The [reference](REFERENCE.md) covers the [borrowing rules](REFERENCE.md#what-the-checker-enforces), [library APIs](REFERENCE.md#using-the-library), [limitations](REFERENCE.md#what-is-left-out) and [how to use the checker in your own metaprogram](REFERENCE.md#using-safe-coil-in-a-project-plan).
