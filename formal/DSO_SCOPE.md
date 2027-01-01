# File search, interposition and return guarantees

One frozen executable needs `libtag.so.1` and calls `read_tag@TAG_1.0`.
Which file must provide the version node? Which file supplies the call?
These questions have different answers when a matching global definition
precedes the dependency. This experiment extends the [single-file
case](DSO_REPLACEMENT.md) to two ordered lists of arbitrary finite length.

## Inputs and independent semantics

* The application is a complete ELF byte list. Search entries are pairs
  of basenames and file contents in probe order. Empty directories contribute
  no entries. Global objects are complete byte lists already loaded in
  binding order ahead of the dependency.
* The [image grammar](lean/AbiLean/DsoImageSpec.lean) relates header
  words and the concatenation of the two logical segments to the input.
  `Layout.read_iff` gives both directions for a mapped interval.
  `Layout.file_byte` locates every byte, including the first byte of RW.
* The [table grammar](lean/AbiLean/DsoTableSpec.lean) constrains every
  16-byte dynamic entry, its terminal pair, the string and symbol slices,
  hash, version and relocation records. `need_iff` and `provide_iff` prove
  both directions between the grammar and the decoders. The decoder
  extracts candidate values by position and checks the entire vector.
* [Search](lean/AbiLean/DsoScopeSpec.lean) uses list factorizations.
  A chosen entry has a prefix with no match. First choose a basename.
  Check the required version on that file. Then choose the first matching
  name and version in the global prefix followed by the chosen file.
  A later directory cannot rescue a version or symbol failure. An
  earlier global definition can rescue a missing symbol. No other
  object can discharge this dependency's version requirement.
* [Observes](lean/AbiLean/DsoScopeRun.lean) records rejection or the
  defining file's bytes and EAX at the continuation after five steps.
  The latter branch uses the machine directly, with the JMP_SLOT word
  updated from the selected definition. It contains no checker verdict
  or assumption that a particular value is returned.

These predicates are independent of the search procedure. They share
the declared ELF constants, primitive word and window operations, table
constraints and machine semantics with it. Correspondence of those rules
to an arbitrary implementation of the dynamic linker is still external.

## Proof obligations

| Theorem | Statement within the profile |
|---|---|
| [all_inputs](lean/AbiLean/DsoScopeDomain.lean) | Exactly the raw inputs satisfying Metadata have a link decision. Exactly those satisfying Supported have a complete inspection. Neither condition requires a successful binding or a specific verdict. |
| [link_iff and Resolution.source](lean/AbiLean/DsoScopeSpec.lean) | The executable search agrees with the two prefix conditions. The winner and its export are justified by input bytes. |
| [inspect_singleton](lean/AbiLean/DsoScopeSingleton.lean) | One directory entry and no earlier objects reproduce every former outcome, including unsupported inputs. |
| [files_to_execution and observes_iff](lean/AbiLean/DsoScopeRun.lean) | For every admitted bias and initial DI/AX, the computed observation equals the independent observation. Relocation, PLT dispatch, read, return and exit use the winner's image. |
| [binding_complete](lean/AbiLean/DsoScopeCompleteness.lean) | On the metadata domain, failure to bind is equivalent to a witness for dependency, version admission or name. No instruction grammar is needed. |
| [replacement_complete and witness_iff](lean/AbiLean/DsoScopeCompleteness.lean) | Starting from an old successful run, losing its promised EAX, including rejection, is equivalent to one unique first failing slot. A wrong value adds the fourth slot, result. |
| [mismatch_iff and terminates](lean/AbiLean/DsoScopeAgreement.lean) | For two returns, a changed value is a first result mismatch on the same application record. Every supported execution rejects at lookup or reaches exit in eight steps. |
| [reorder and no_cutoff](lean/AbiLean/DsoScopeOrder.lean) | Two earlier bindings in opposite order change the result. No fixed entry prefix, even with total length and global list, decides the value contract. |

The second contract is behavioral. Changing a function's result need
not be a binary binding failure. Changing its defining file need not be
a failure of either contract. A source compatibility judgment would
require a separate recompilation contract. No source judgment follows
from these two contracts.

## Nondeterministic choices

[DsoAlternatives](lean/AbiLean/DsoAlternatives.lean) allows sets of scopes.
Every admitted new choice must return a value possible under some old
choice. A new rejection or an additional value breaks this positive
specification. Old failures grant no permission for future failures.
The guarantee is vacuous if no new choice is permitted. Supplying a
nonempty set is the caller's responsibility when modeling a deployment.

`Preserves.trans` proves composition. `alternatives_complete` characterizes
failure even for infinitely many choices. Excluding a value from all old
choices can require a universal argument. For finite lists `batch_domain`
and `batch_correct` justify an executable checker. One unsupported choice
invalidates the batch. The [directional example](lean/AbiLean/DsoScopeOrder.lean)
allows narrowing {7,11} to {11} and rejects widening {7} to {7,11}.

## A sharp bound for the frozen client

[DsoScopeCover](lean/AbiLean/DsoScopeCover.lean) proves a finite
representative theorem even for infinitely many possible ordered scopes.
The fixed application passes the same eight bytes on every returning run.
A four-byte read within that record starts at offset 0, 1, 2, 3 or 4.
The observations for the value contract therefore include at most five
different register values and three refusal stages. Supplier identity
and link-map addresses are deliberately erased by this observation.

`representatives` selects at most eight scopes from a supported family,
preserving all these observations. `small_comparison` gives at most eight
on each side and proves the batch answer equivalent to refinement of the
whole families. This uses classical selection. Discovering representatives
of an arbitrary set remains a separate problem. The no-cutoff theorem
rules out deciding the contract by looking at a fixed directory prefix.

[DsoScopeSharp.minimal](lean/AbiLean/DsoScopeSharp.lean) proves the bound
is attained for the concrete executable. The three rejected lookups are
distinguished, including closed-search absence. The five reads give the
following observations.

| Offset | EAX in Lean and separate reader harness | Frozen client exit |
|---:|---:|---:|
| 0 | 7 | 7 |
| 1 | 184549376 | 0 |
| 2 | 720896 | 0 |
| 3 | 2816 | 0 |
| 4 | 11 | 11 |

[The window experiment](experiments/dso_windows.py) uses byte copies to
compile the interior reads. The packed files equal the kernel inputs.
A separate caller links each same reader object and prints its full result.
The experiment compares the linked function bytes to the bytes in the DSO.
The theorem `exit_collision` proves that comparing exit status alone can
lose a change of result.

## Limits of finite evidence

[ReturnLimits](lean/AbiLean/ReturnLimits.lean) studies a separate contract
of eventual return. The baseline always returns on a fixed input.

* With unbounded tree data and time, the file defines a finite programming
  syntax, its executable bounded evaluations, quotation and bounded
  search over certificate indices. A search succeeds eventually exactly
  when a certificate is accepted. A diagonal program runs this search
  on its own description. For every sound verifier expressible in the
  language, `missed_break` constructs a divergent replacement with no
  accepted certificate. A finite vocabulary of causes can still contain
  a divergence label. A complete effective verifier for that label would
  contradict `no_exact_certificates`.
* For a closed deterministic machine with a complete list of N states,
  `FiniteMachine.decide_divergence` checks times 0 through N−1.
  `finite_certificates` proves that a repeated state by time N with
  no earlier stop is necessary and sufficient for divergence.

Transferring the negative theorem requires a translation preserving the
loss of return and a simulation of the proposed verifier, as stated in
`transfer`. No such translation for general C or C++ is supplied here.
The positive result requires a finite inventory of complete configurations,
including the environment. A 64-bit pointer width does not establish this
condition for an open process.

## Native checks and reproduction

From the repository root, use Linux x86-64, glibc, GCC, G++, GNU objcopy,
Python 3.11+ with pyelftools and Lean 4.15.0. Use a temporary directory that permits execution.

```sh
(cd formal/lean && lake build && lake env lean DsoScopeAudit.lean)
out=$(mktemp -d)
python3 -m formal.experiments.dso_scope --out "$out" --check-lean
python3 -m formal.experiments.dso_windows --out "$out/windows"
d="$out/c17"
(cd formal/lean && lake env lean --run DsoScopeInspect.lean -- \
  "$d/client" "$d/missing/libtag.so.1" -- \
  "$d/altChanged/libalt.so.1" "$d/auxOld/libaux.so.1")
```

The final command predicts 11 and the path of libalt.so.1. Reversing the
last two arguments predicts 7 and libaux.so.1. The first `--` terminates
Lean's options. The second separates directory entries from earlier objects.

The [native experiment](experiments/dso_scope.py) runs the [13 cases](lean/AbiLean/DsoScopeExamples.lean)
for each of C17 and C++17, with a fixed C-compatible entry point. The
`scope.json` receipts link to glibc diagnostics and Lean output. The script
checks link-map order, the file used for version admission, the binding
target or failure stage, immutable bytes, and the process exit status.
The process exposes only the low byte of EAX. No live GOT or full
register measurement is made.

## Remaining trust and exclusions

Input files, I/O, compiler and packer provenance and trace collection remain
external. The model assumes the supplied directory and global orders,
valid loaded objects and stable memory. It does not reconstruct filesystem
access, aliases, default search paths, caches, hardware capabilities,
namespaces, loader tokens, permissions or the process environment. A
preloaded SONAME that would satisfy the dependency by reuse is unsupported.

The [ELF and instruction restrictions](DSO_REPLACEMENT.md) still apply
per object. There is one mandatory dependency, one strong versioned
function per object, fixed tag order, SysV hash and eager binding. There
is no general dependency graph, lazy resolver, IFUNC, TLS, constructor,
weak lookup, C++ virtual dispatch, asynchronous fault or concurrency model.
Only the winning object's mapping is executed. Correctness of glibc,
Linux admission, CPU semantics and the mapping of original C/C++ types
to bytes is outside these theorems.
