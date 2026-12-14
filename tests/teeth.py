#!/usr/bin/env python3
"""Check that tests/diff.py can tell a broken checker from a working one.

    python3 tests/teeth.py [N [NAME…]]

Each weakening below removes one rule from src/checking.coil. With it applied,
either a hand-written case (tests/run.py) must be wrongly accepted, or diff.py
over N random programs (default 600) must find a program the checker accepts
and the model refuses. When the compiler independently checks a generated
body, removing the call-site check must lose its diagnostic. Mutate a private
copy, so a concurrent build can never pick up a weakened checker.
"""
import os, shutil, subprocess, sys, tempfile

source = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (name, what is lost, text in the checker, its replacement)
WEAKENINGS = [
    ("late-load", "a consumer reads through a reference after the scope drops its owner",
     "(reads-after-scope? cx e want)",
     "false"),
    ("no-exclusive", "nothing is checked against the loans alive",
     "(when (and (or any (.excl l))\n                   (overlap? (.place l) q)",
     "(when (and false\n                   (overlap? (.place l) q)"),
    ("no-escape", "a reference may leave the scope of what it refers to",
     '(fail! node (text3 "safe: a reference to `" (meta/source (.binder l)) "` would outlive it"))',
     "0"),
    ("no-call-loans", "a returned reference carries no loans from the call's arguments",
     "(_ (carrying all))",
     "(_ (carrying (.empty-loans cx)))"),
    ("no-arg-loans", "an argument's loans are not alive while later arguments are evaluated",
     "(reserve-loans! (mut cx) carried)",
     "0"),
    ("no-let-loans", "a let-bound reference holds no loans",
     "(hold! (mut cx) serial (.loans r))",
     "0"),
    ("no-subplace", "a loan on part of a place does not protect the whole",
     "(or (prefix? a b) (prefix? b a)))",
     "(prefix? a b))"),
    ("move-while-lent", "an owner is moved while it is lent shared",
     '(check-write! cx node q "moved")',
     "(check-read! cx node q)"),
    ("match-no-loans", "a match arm's reference holds no loan on the matched place",
     "(hold! (mut cx) serial lent)",
     "0"),
    ("raw-anywhere", "raw memory is followed outside unsafe",
     "(if (raw-ok? cx node)",
     "(if true"),
    ("temporary-kept", "a reference into a temporary is kept past its statement",
     '(fail! node "safe: this keeps a reference into a temporary past the statement it was made in; bind the temporary to a name")',
     "0"),
    ("view-no-loans", "a view a call returns carries no loans from the call's arguments",
     "view (Res :loans all :fresh true)\n            :else",
     "view (Res :loans (.empty-loans cx) :fresh true)\n            :else"),
    ("view-moved", "a view moved out of a local leaves its loans behind",
     "(Res :loans (if (head-is? q \"loc\") (loans-of cx (primitive/code-int (get q 1))) (shared-loan q))",
     "(Res :loans (.empty-loans cx)"),
    ("view-passed", "a view passed by value lends the result nothing",
     "(set! all (union all (view-argument-loans (mut cx) arg param r))))",
     "0)"),
    ("view-generic", "a view is passed for a type parameter, which can store it",
     '(fail! arg "safe: a view is passed where it could be stored; it can only be a local, an argument that names its type, or a result")',
     "0"),
    ("view-copied", "a view over an exclusive reference can be copied",
     '(fail! e "safe: a view that can be copied is made from an exclusive reference; a view over one is moved, so its type needs a Drop")',
     "0"),
    ("dead-source", "a reference borrowed through one that is no longer named forgets what that one borrowed",
     "(holder-counts? cx (.holder l) (+ depth 1)))",
     "false)"),
    ("loop-once", "a name used in a loop is not counted as used by the loop's next turn",
     '(or (= text "loop")',
     "(or false"),
    ("guard-unpinned", "a view that is dropped gives up its loans when it is last named",
     "(push! (mut (.pinned cx)) serial))",
     "0)"),
    ("view-stored", "a view is stored in a struct",
     '(fail! value "safe: a view is stored; it can only be a local, an argument or a result")',
     "0"),
    ("quiet-drop-anywhere", "any module may say a view's drop is quiet, letting a lock's loans end before it unlocks",
     "(check-quiet-drop! module form)",
     "0"),
    ("dyn-copied", "a trait object is lent shared, so one call can be given it twice",
     "(if (and (dyn-local? node t) (match want (WDiscard [] false) (WExcl [] false) (_ true)))",
     "(if (and false (match want (WDiscard [] false) (WExcl [] false) (_ true)))"),
    ("dyn-coercion", "a function body can return a raw pointer as a trait object",
     "(when (primitive/code-dyn-coercion? form)",
     "(when false"),
    ("dyn-from-raw", "a trait object is made from a raw pointer outside unsafe",
     '(need-unsafe! cx e "a trait object made from anything but (mut PLACE) or another trait object")',
     "0"),
    ("trait-self-raw", "a raw pointer is given to a trait's method as what it works on outside unsafe",
     '(need-unsafe! cx arg "a raw pointer given to a trait\'s method as what it works on")',
     "0"),
    ("dyn-stored", "a trait object is stored in a struct",
     '(fail! value "safe: a trait object is stored; it is an exclusive reference: a local, an argument or a result")',
     "0"),
    ("literal-unchecked", "the body of a function literal whose parameter types were inferred is not checked",
     "(check-function! (mut (.declarations cx)) (.user cx) typed 2 (.tparams cx) `() (.closures cx) (.droppable cx))",
     "0"),
    ("borrows-unchecked", "a function may return what a parameter its :safe/borrows leaves out was lent",
     '(fail! form "safe: this returns a reference to what a parameter its :safe/borrows leaves out was lent")',
     "0"),
    ("two-phase-unchecked", "an argument lent exclusively may still be held by another argument when the call begins",
     '(fail! e "safe: one argument of this call lends a place exclusively and another still holds a loan on it")',
     "0"),
    ("gives-up-any", "a scope gives up to its statement whatever loan on its own local its value holds",
     "(primitive/code-sym? (value-form node))\n                      (primitive/bound-identifier=? (.binder l) (value-form node)))]",
     "true)]"),
    ("dyn-result-fresh", "a trait object returned by a call keeps nothing lent",
     "(dyn-value-of? e t) (carrying all)",
     "(dyn-value-of? e t) (fresh cx)"),
    ("par-any-view", "par's expansion may hand another thread any view, a held lock's too",
     "(cross-thread? content))))",
     "true)))"),
    ("any-trait-checked", "a method of any trait is taken to be checked code",
     "(checked-type? cx (get signature 3))))",
     "true))"),
    ("arena-crosses", "par may hand its other thread a shared reference to an arena",
     "(reaches-one-thread? cx t `()))\n      (fail! arg",
     "false)\n        (fail! arg"),
    ("arena-fields-unseen", "a struct holding an arena is not seen to reach it",
     "(when (reaches-one-thread? cx (primitive/code-field-type t i) more)",
     "(when false"),
    ("view-literal-fresh", "a view built from its fields holds none of their loans",
     "(if view (Res :loans all :fresh true) (fresh cx))",
     "(fresh cx)"),
    ("keeps-unvouched", "a function may say :safe/keeps without vouching for its body",
     '(fail! form "safe: a function that says :safe/keeps vouches for where the view goes: its whole body is one (unsafe …)")',
     "0"),
    ("arena-owner", "an owner may be put in an arena, which drops nothing it holds",
     "(if (and (in-arena? t) (> (len t) 1) (not (arena-safe? cx (get t 1) `())))",
     "(if false"),
    ("closure-param-stored", "a type parameter bounded by a closure trait is not used as a view",
     "(and (> (len (.closures cx)) 0) (primitive/code-sym? t)\n           (primitive/code-sym? (closure-bound-of (.closures cx) t)))",
     "false"),
    ("closure-any-generic", "a view is lent to any generic function's reference parameter",
     "(and (primitive/code-sym? trait)\n              (or (match (primitive/code-type-traits t)",
     "(or true\n              (or (match (primitive/code-type-traits t)"),
    ("alloc-unsealed", "any module may implement Alloc",
     '(fail! form "safe: only safe.alloc implements Alloc; give a collection another allocator through a Lease")',
     "0"),
    ("linear-dropped", "a linear value may be dropped where elaboration drops it",
     "(when (and (not (symbol-is? (get d 3) \"given\")) (linear-left? g t (get d 2)))",
     "(when false"),
    ("linear-moved-parts", "a linear struct counts as taken apart when any field is moved out",
     "(unless (head-is? (moved-in moved (primitive/code-str (primitive/code-field-name t i))) \"whole\")\n                   (return-from :all false))",
     "0"),
    ("linear-to-droppable", "a linear value may go to a type parameter bounded Droppable",
     "(when (and (> (len drop-params) 0) (linear-for-droppable? (generics-of cx) param t drop-params))",
     "(when false"),
    ("linear-generic-unbounded", "a type parameter not bounded Droppable is taken as droppable",
     "(name-in? t (.tparams g)) (not (name-in? t (.droppable g)))",
     "(name-in? t (.tparams g)) false"),
    ("linear-destroy-holder", "destroy may drop the linear values inside what it ends",
     '(fail! arg "safe: destroying this would drop the linear values it holds; take them out first")',
     "0"),
    ("linear-copied", "a linear type may be plain data, which Coil copies",
     '(fail! form "safe: a linear type is moved, never copied; this one is plain data, which Coil copies, so give it a drop of its own")',
     "0"),
    ("linear-par-result", "par omits its call-site diagnostic for a dropped linear result",
     '(fail! arg "safe: par drops what its first call returns, so that call returns nothing linear")',
     "0"),
    ("linear-borrowing-impl", "an impl for a linear type may borrow what its trait takes by value",
     '(fail! p "safe: an impl for a type that may be linear takes by value what its trait takes by value: a call through a bound gives it up")',
     "0"),
    ("by-address-unseen", "a linear owner passed by address is not seen by a Droppable type parameter",
     "(and (primitive/code-list? t) (= (len t) 2) (or (ref-type? t) (raw-pointer? t))\n             (not",
     "(and false\n             (not"),
    ("view-assign-widens", "a view local may be given a view of what it does not borrow",
     '(fail! (get e 2) "safe: a view local is given only a view of what it already borrows; this one borrows what the local does not")',
     "0"),
    ("linear-held-unseen", "what holds a linear value is not linear itself",
     "(when (linear? g (primitive/code-field-type t i) more)\n                      (return-from :found true))))\n                (primitive/TypeShape::SumShape []\n                  (for [v 0 (primitive/code-variant-count t)]\n                    (for [i 0 (primitive/code-variant-fields t v)]\n                      (when (linear? g (primitive/code-variant-field-type t v i) more)",
     "(when false\n                      (return-from :found true))))\n                (primitive/TypeShape::SumShape []\n                  (for [v 0 (primitive/code-variant-count t)]\n                    (for [i 0 (primitive/code-variant-fields t v)]\n                      (when false"),
    ("loop-runs-once", "a loan made before a loop ends within its first turn",
     "(and (not (holds-occurrence? parent binder)) (names? parent binder bid))",
     "false"),
]

n = sys.argv[1] if len(sys.argv) > 1 else "600"
only = sys.argv[2:]
missed = []
with tempfile.TemporaryDirectory(prefix="safe-teeth-") as workspace:
    # Keep the manifest's sibling dependency valid in this private copy.
    root = os.path.join(workspace, "safe-coil")
    os.mkdir(root)
    os.symlink(os.path.join(os.path.dirname(source), "meta-meta-coil"),
               os.path.join(workspace, "meta-meta-coil"), target_is_directory=True)
    for name in ["tests", "src", "model", "examples"]:
        shutil.copytree(os.path.join(source, name), os.path.join(root, name))
    shutil.copyfile(os.path.join(source, "Coil.toml"), os.path.join(root, "Coil.toml"))
    if "COIL" in os.environ and os.sep in os.environ["COIL"]:
        os.environ["COIL"] = os.path.abspath(os.environ["COIL"])
    checker = os.path.join(root, "src", "checking.coil")
    with open(checker) as f:
        original = f.read()
    def hand_written():
        return subprocess.run([sys.executable, os.path.join(root, "tests", "run.py")],
                              cwd=root, capture_output=True, text=True)
    baseline = hand_written()
    if baseline.returncode:
        sys.exit("Unmodified checker failed:\n" + baseline.stdout + baseline.stderr)
    for name, lost, text, replacement in WEAKENINGS:
        if only and name not in only:
            continue
        if original.count(text) != 1:
            sys.exit(f"{name}: the text to replace occurs {original.count(text)} times in src/checking.coil")
        with open(checker, "w") as f:
            f.write(original.replace(text, replacement))
        cases = hand_written()
        if cases.returncode not in (0, 1) or "cases behave as intended" not in cases.stdout or "COMPILER FAILED" in cases.stdout:
            sys.exit(f"{name}: test failure:\n{cases.stdout}{cases.stderr}")
        if name == "linear-par-result":
            expected = "bad_linear_par_result.coil: MISSING DIAGNOSTIC par drops what its first call returns"
            if expected in cases.stdout.splitlines() and "is dropped here" in cases.stdout:
                print(f"if {lost}: missing diagnostic caught (worker still rejected)", flush=True)
            else:
                print(f"if {lost}: expected a refusal only in the worker\n{cases.stdout}", flush=True)
                missed.append(name)
            continue
        accepted = [l.split(":")[0] for l in cases.stdout.splitlines() if l.endswith(": ACCEPTED")]
        if accepted:
            print(f"if {lost}: found by a hand-written case ({' '.join(accepted)[:60]})", flush=True)
            continue
        env = dict(os.environ, SAFE_DIFF_OUT=os.path.join(root, "build", "teeth"))
        r = subprocess.run([sys.executable, os.path.join(root, "tests", "diff.py"), n, "1"],
                           cwd=root, capture_output=True, text=True, env=env)
        found = [l for l in r.stdout.splitlines() if l.startswith("THE CHECKER ACCEPTS")]
        if r.returncode == 1 and found:
            print(f"if {lost}: found ({found[0].split(': ')[1][:60]})", flush=True)
        else:
            missed.append(name)
            print(f"if {lost}: NOTHING FOUND\n{r.stdout[-600:]}{r.stderr[-600:]}", flush=True)
sys.exit(1 if missed else 0)
