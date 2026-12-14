# safe-coil

## Summary

A memory-safe Coil, written as a metaprogram that restricts ordinary Coil. Owners are moved,
references are second-class and end at their last use, a call may not take two exclusive
references to the same place, and raw memory is reached only inside `(unsafe …)`. The rules
are modelled first in PLT Redex (`model/`); the checker (`src/check.coil`, used with
`coil check FILE --use safe.check`) follows the model and is tested against it on generated
programs. The library (`safe.vec`, `safe.str`, `safe.map`, `safe.sync`, `safe.thread`, …) is
built from unsafe Coil behind safe interfaces. Applications can select `safe.strict` to
keep explicit unsafe code in the library. See [the README](README.md) to get
started and [the reference](REFERENCE.md) for the system interfaces,
optional compression package and independent client tests.

Projects that combine metaprograms can import `safe.interop` and put its
`safe.ownership` check in an `interop.plan`. The project supplies the program
view, scope and optional private declarations. Both this check and
`safe.strict` use `safe.library`. The `interop` package is a path dependency on
the sibling `meta-meta-coil` checkout. Its `examples/live-safe` demonstrates
using the same Safe Coil pass with two different program transforms.
