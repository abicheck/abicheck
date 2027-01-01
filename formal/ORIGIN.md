# Which shared object supplied the bytes?

Two runs of a fixed client can both end with `exit(123)` while the two
imported readers return different pairs. The program computes a 32-bit
sum of sixteen times the first word and the second word. Both (7,11)
and (6,27) give 123. Reopening the library path after an atomic
replacement can attribute the second pair to the first execution.

This profile retains the actual DSO objects in a controlled Linux
experiment. It extends [discovery](DISCOVERY.md) on Linux x86-64 SysV
LP64 with two installation directories, one fixed executable, two
reader libraries, a required data provider and an optional preload.
A provider must be found. An incompatible version or missing definition
can still prevent execution. A stale copy now fails when compared with
independent bytes from the retained object.

## Exact result and counterexample

[OriginUnique.unique](lean/AbiLean/OriginUnique.lean) compares **any two
accepted explanations** with a fixed host and preload. They can use
different search trees, descriptor assignments, addresses, pipe numbers,
normalized traces, diagnostics and reported statuses. Equality of the
original annotated trace determines the winning provider's key. Agreement
of the inventories at that one key implies equal selected files and
equal reports. No equality of the reconstructed search orders or of
unvisited files is assumed. The theorem concerns the required provider.
An earlier object may supply either or both imported words, which is
why the preload must be held fixed.

[OriginLimit](lean/OriginLimit.lean) gives precise bounds for a pinned
client without a preload. Fix a valid baseline accepted for the original
file, with a debug value below 2⁶⁴. The baseline is a premise about one
input. Existence of a Linux run for each alternative is outside the claim.

| Available evidence | Possible ordered return pairs in the model |
|---|---:|
| Strict baseline evidence including full syscall argument 123, same annotated trace, independently trusted bytes at the winning key | 1 |
| Same two traces and status, bytes attributed to the key can change together with the candidate | 2³² |

For the upper bound in the second row even other searches and preloads
are allowed. For the lower bound it suffices to vary eight bytes in the
candidate and to report those bytes for the same key. The two 32-bit
words obey `(16*x + y) mod 2^32 = 123`. Every first word has exactly
one compatible second word. The construction preserves the annotations,
keys and seal masks. [The metadata lemma](lean/AbiLean/OriginAlternate.lean)
describes different explanations of the evidence. It performs no
mutation of a sealed Linux object. In this edit family recovering the
pair from a further independent measurement with at most 2ᵏ values is
possible exactly when k ≥ 32. One first word suffices. This is separate
from preserving arbitrary reads or distinguishing all ELF files.

## Chain of evidence

1. The launcher builds fresh DSOs and copies them into separate Linux
   memfds. It sets and reads back the write, growth, shrink and seal
   seals (mask 15), keeps descriptors 32–36 in the parent as applicable
   and passes them to the child. Links inside a private tree point at
   `/proc/self/fd/N`. The launcher checks device, inode, size and bytes
   around execution and archives the result of `pread` on the retained
   object. The executable stays unchanged across all 44 cases in a build.
2. [OriginTrace](lean/AbiLean/OriginTrace.lean) checks a proposed
   normalization by reconstructing the annotated text line for line,
   including the pipe, failed opens and terminal newline. The parser
   checks the earlier diagnostic and syscall language.
   [OriginPlan.matched](lean/AbiLean/OriginPlan.lean) projects that
   already validated stream to exactly one successful open, a reservation,
   a fixed overlay and a close per DSO, in load order. Descriptor 3 is
   reused. Each group has the same decimal object annotation throughout.
3. [OriginReceipt.verify_iff](lean/AbiLean/OriginReceipt.lean) proves both
   directions of the executable acceptance check. Each loaded role
   requires a distinct key, a sample with mask 15 and exact equality of
   the selected ELF bytes to that sample. The archive manifest's SHA-256
   is an integrity check used by Python. Equality in Lean compares the
   full byte arrays. [OriginLast](lean/AbiLean/OriginLast.lean) proves
   that the last annotated close determines the required provider's key.
   Lexical validity matters, since alignment in isolation could admit
   an extra malformed line.
4. [OriginStore](lean/AbiLean/OriginStore.lean) models publication,
   acquisition, mapping, close and mutation. It allows modification of
   unsealed objects. An attempted mutation of an inventoried object is
   denied. [OriginMapping.realize](lean/AbiLean/OriginMapping.lean)
   constructs a run in trace order, allowing arbitrary path publications
   before and between the two mappings after each open. Both logical
   mapping records keep their backing bytes through every successful
   suffix, including reuse of the descriptor. These are backing records
   before private writes. The overlay determines which mapping is
   visible at each virtual address.
5. [OriginClosed.through_stop](lean/OriginClosed.lean) connects those
   records to one selected set of ELF images, ordered matches, initial
   memory, relocation stores and terminal result. It covers all read
   windows within the selected DSO load segments after the same writes.
   On return the same execution supplies the syscall register and status.
   A version refusal or lookup failure retains its actual modeled stop.

## Coverage denominator

The observation retains the **index** of the winning directory, preload
presence and the ordered address-free checks, bindings, missing names and
protection marks. It omits paths, numeric identifiers, addresses, timing,
return words and status. Two of the [26 discovery views](DISCOVERY.md)
have no file to measure. Each of the two possible winning indices has
the following possibilities when a provider is present.

| Preload | Version refusal | Missing peer | Missing slot after peer | Both bound | Total per index |
|---|---:|---:|---:|---:|---:|
| Absent | 1 | 1 | 1 | 1 | 4 |
| Present | 1 | 1 | 2 | 4 | 8 |

[OriginViews](lean/OriginViews.lean) proves membership for every
accepted receipt and both directions of realization for the deployment
model with measured objects. The lower bound constructs inventories
and executions with an existing pinned host at any allowed placement.
Every list covering these modeled views must have at least **24** entries.
[OriginMatrix.check_iff](lean/OriginMatrix.lean) compares both sets
of rows. The rendering is injective on views. Repetition cannot conceal
a missing view. These results establish completeness for this particular
observation on the stated model. They give no percentage for the set of
all ABI, source API or behavior changes.

## Diagnosing a replacement

[OriginLoss.recover](lean/AbiLean/OriginLoss.lean) computes a report from
the fixed host, the specified preload, the last annotated close and the
inventory. Certification is still necessary before using this reduction.
It checks which close is last, the selected files, both mappings and all
the remaining evidence.

Consider **any two accepted receipts** for the same host, with the first
returning x, y and status n. Their searches, placements and preloads can
differ. The following two observations give different loss criteria.
Each failure has a unique witness. Conversely each witness implies loss.

| Required contract | Local witnesses on the second receipt | Catalog size |
|---|---|---:|
| Both return words and the associated process status | Rejection of the version, missing peer, missing slot, or the first unequal byte among the four bytes of A followed by the four bytes of B | 11 |
| Successful return with the same process status | The same three refusals or a change in the low byte of the combined result | 4 |

The checker evaluates these witnesses without receiving the replacement
report or the proposed search tree. The proofs of `pair_loss` and
`exit_loss` eliminate faults and full misses from the wider page
catalogs using successful owner selection and the normal page policy.
The `changes` theorem connects both equivalences to the executable
lists of labels. These catalogs fix the granularity of the observations.
They do not count all possible root causes in a source program.

## Linux cross-check

GCC 14.2 and Clang 19.1 each built C17 and C++17 fixtures using GNU ld
2.44, glibc 2.41 and strace 6.13. The same results held in every build.
The C++ fixtures exercise the same exported interface. This does not
validate arbitrary Itanium C++ class layouts or source elaboration.

| Measurement | Per build | Four builds |
|---|---:|---:|
| Captures | 44 | 176 |
| Different views | 24 of 24 | 24 of 24 in each |
| Returned | 28 | 112 |
| Version, missing peer, missing slot | 4, 6, 6 | 16, 24, 24 |
| Retained objects, including unvisited alternatives | 184 | 736 |
| Loaded objects and successful closes | 154 | 616 |
| File mappings | 308 | 1,232 |
| Failed path probes | 356 | 1,424 |

The old client returns (7,11) and exits with status 123. Among the
44 cases in each build, **40** violate the word contract and **30**
violate the exit contract. The difference is ten changed pairs that
still end with status 123. All **11** word diagnoses and **4** exit
diagnoses occur in each build. Eight additional fixtures toggle one
bit at each successive byte of the two little-endian words. The archived
ELF comparisons check the offsets and equality of all other bytes.
Changing the low byte of A or B produces status 107 or 122 respectively.
The other six changes alter the full syscall argument but preserve 123
in the parent. Both contracts distinguish failure to return from a
successful return with the same numerical process status.

Each case has a normal run, a separate word probe and a traced run.
The probe is an independent execution. The captured process does not
print both words. Four post-exit replacements reproduce the stale path
problem. An ordinary receipt accepts (6,27) for the old trace. The
extended checker rejects a stale candidate, stale sample, missing write
seal, duplicate key, wrong mapping label, wrong close label, wrong pipe
and reversed mapping order in every build. Changing both copies together
passes and illustrates the authentication premise. These control cases
are separate from the 176 captures.

## Trust boundary

The trusted inputs include the selected runtime and environment, the
complete filtered syscall trace and separate stderr stream, unchanged
host bytes, and the independent association of each key with its retained
file and seal measurements. A decimal memfd name can be reused. Linux,
procfs, the launcher, strace and archive custody supply this association
in the experiment. The proof checks consistency of supplied strings and
arrays. It cannot authenticate the observer or reconstruct missing events.
A modeled publication before an open supplies the measured key. The proof
constructs compatible histories and leaves actual kernel history external.
A successful suffix of this machine cannot unmap or repurpose a logical
mapping. The proof covers neither arbitrary concurrent changes nor private
writes outside the modeled patch list.

The earlier [discovery assumptions](DISCOVERY.md#trust-boundary-and-exclusions)
continue to apply. Missing transitive files with cache lookup, writable
ordinary files, aliasing one key between roles, the kernel's initial
mapping of the client, BSS, lazy binding, arbitrary GNU hash and IFUNC,
TLS, dynamic loading and unbounded behavior remain outside this result.
A rejected receipt means that the proof does not apply to that evidence.
It does not by itself diagnose an ABI regression.

## Changing files after a baseline

[Ordinary files](LIFETIME.md) reuse the measured bytes of each selected
object and the ordered stores from this proof. A separate private mapping
model asks what a later change could still affect. The transfer holds for
the same fixed layout, bindings and stores. No writes to sealed objects
are required. A further contract handles a history of mutable files
when the operations and their order are given.

## Reproduce

Use Lean and Lake 4.15.0. The first command checks all dependencies.
CI runs the shorter form only after rebuilding discovery.

```sh
bash formal/experiments/origin_kernel.sh
# After discover_kernel.sh in the same tree
bash formal/experiments/origin_kernel.sh --reuse-discover
```

[OriginAudit](lean/OriginAudit.lean) audits all theorem declarations in
the 14 new proof modules, including generated auxiliaries. Its transitive
allowlist contains only `propext`, `Classical.choice` and `Quot.sound`.
The compiled evidence checker, file I/O and JSON conversion are outside
the Lean kernel. The kernel checks the theorems about model functions.

For a new controlled Linux run use Python with pyelftools, GNU binutils,
a writable private temporary directory, procfs, memfd sealing and
permission to trace the newly launched fixtures. Use the native compiler
ahead of any compiler bundled with Lean.

```sh
out=$(mktemp -d)
bash formal/experiments/origin_replay.sh "$out/gcc" gcc
bash formal/experiments/origin_replay.sh "$out/clang" clang
```

To check a saved run without executing archived ELF, repeat the following
for each compiler using the corresponding output directory.

```sh
python -B -m formal.experiments.origin_compare "$out/gcc/native" --negative --out "$out/rechecked.json"
cmp "$out/gcc/checked.json" "$out/rechecked.json"
(cd formal/lean && lake env lean --run OriginTable.lean -- "$out/rechecked.json")
```
