# Choosing a shared library before binding

An unchanged client passes the low 32 bits of `16 * a + b` to Linux.
The parent sees the low eight bits. In one
test it reads **7 and 11**. After replacing the data library it reads
**6 and 27**. Both processes call `exit(123)`. Hold either run's
loader log and filtered syscall trace fixed. Lean accepts that evidence
with either candidate file and predicts a different pair for each.
The data that distinguishes the files never appears in the logs.

This gives a concrete limit on what we can infer from a deployment
without knowing which bytes the loader mapped. It also gives a way to
test whether an extra observation closes that gap.

## What is established

The [earlier startup check](STARTUP_EVENTS.md) starts at the version
checks, or at the last error for a missing dependency. This stage also
accounts for the preceding search, the creation of each link map and
the corresponding file operations. It uses the same [two readers and
one required data owner](OWNER_SELECTION.md).

For one unchanged client, the following observations have different
contracts. Choose the contract before deciding whether an upgrade broke it.

| Observation | Result within the profile |
| --- | --- |
| Versions, binding winners, refusals, relocation starts and RELRO | [Ten ordered sequences](lean/SealClosed.lean) after dropping addresses, file identities and client values |
| Those events plus preload presence and which directory supplied the owner | [Exactly 26 views](lean/DiscoverClosed.lean), all realized on one client with kernel-checked ELF inputs |
| First change of this extended view from a ready baseline | [Seven necessary and sufficient diagnoses](lean/DiscoverMismatch.lean), each attainable from one baseline |
| First change of the two returned words or loss of normal exit with a promised status | [Separate equivalences](lean/AbiLean/DiscoverContract.lean) using the existing 30 pair and 23 exit labels |
| Full sequence of directory probes with unrestricted finite directory lists | [No finite set of traces suffices](lean/AbiLean/DiscoverLimit.lean), even with fixed selected file and fixed report |

The winner is an index in search order. Reversing the directories
changes which pathname that index names. The pair and status proofs
reuse the earlier witness lists under the normal page policy. They
do not assert that every listed page failure is attainable here.

The number 26 counts views, including successful ones. It is independent
of the number of runs in the experiment. With no candidate there are
two views, one for each preload state. For **each** winning directory,
there are four outcomes without a preload and eight with one.

| Where resolution ends | Without preload | With preload |
| --- | ---: | ---: |
| Required version missing | 1 | 1 |
| Missing `peer` | 1 | 1 |
| Missing `slot` after binding `peer` | 1 | 2 |
| Both symbols bound | 1 | 4 |

[DiscoverKinds.upper](lean/DiscoverKinds.lean) proves the bound for all
accepted inputs with this order. [DiscoverPinned](lean/DiscoverPinned.lean)
checks both readers and the individual data files. The proof of
[DiscoverClosed.exact_iff](lean/DiscoverClosed.lean) constructs the plans
and model executions in the other direction, for every valid placement,
64-bit debugger value and modeled visit policy. It does not require an
OS run as a premise. It makes no promise that a particular machine will
allow every placement. A preload that supplies neither symbol combined
with a missing `slot` was absent from the original 24 deployments. The
construction reuses two of their files together.

For an explicit contract preserving this view, compare preload presence
first, then directory index or absence, then the ordered startup marks.
The remaining five diagnoses are a version refusal, either of the two
missing names, and a different winner for either name. A loss of the
dependency changes the directory field. Each comparison has at most one
first diagnosis under this order. [DiscoverIdentity.changed](lean/DiscoverIdentity.lean)
connects two verified receipts to this equivalence when the original
client returned. A path change alone need not change either result.

For an arbitrary family of deployments admitted to the two-directory
model, [DiscoverMismatch.cover](lean/DiscoverMismatch.lean) selects at
most 26 representatives preserving exactly the attainable views.
For a fixed baseline, seven replacements suffice for the attainable
first diagnoses. These are existence statements. Computing the
representatives of an arbitrary infinite family can require unavailable
information. For unbounded search lists, inserting any number of distinct
empty directories before a hit preserves the client observation and
produces an arbitrarily long record. This last theorem concerns
`OwnerPath` lists, independent of Linux environment size limits.

## From files and logs to a report

[DiscoverCheck.verify_iff](lean/AbiLean/DiscoverCheck.lean) characterizes
the diagnostic check in steps 1–5. The command line also requires step 6.
[DiscoverExit.verify_iff](lean/AbiLean/DiscoverExit.lean) proves the
equivalence for this stricter check. A rejected receipt gives no
compatibility verdict.

1. The fixed client names both readers in order. Their requests use
   the same required file name. ELF tables supply the import names
   and strong version keys. [DiscoverSearch](lean/AbiLean/DiscoverSearch.lean)
   records consecutive directory attempts. Each step before a hit
   has a missing entry or object. The first present object ends the
   search, even if it later fails validation. Changing an unvisited
   suffix cannot rescue an incompatible version.
2. [DiscoverImages](lean/AbiLean/DiscoverImages.lean) checks the selected
   bytes. [DiscoverMap](lean/AbiLean/DiscoverMap.lean) derives the
   dynamic address, entry, program header address, count and span.
   The preload and readers still have link maps if the owner is absent.
   The [plan](lean/AbiLean/DiscoverPlan.lean) fixes the diagnostic text,
   every `openat` result, both file mappings per selected DSO and each
   close. The path used for version checks and binding is computed from
   the winning directory.
3. [DiscoverStrace](lean/AbiLean/DiscoverStrace.lean) consumes the filtered
   strace output through a final exit and newline. It takes the successful
   stderr write counts, reads protections and retains ordinary file
   operations verbatim. An anonymous 8192-byte read-write allocation
   can be erased only outside all reserved images. The cache mapping
   keeps its place and must also be disjoint after rounding up to pages.
   [DiscoverTape](lean/AbiLean/DiscoverTape.lean) proves agreement at
   every occurrence, using the exact number of preceding stderr bytes.
   Moving a mapping across a write can therefore fail even when each
   list of operations in isolation still matches.
4. [DiscoverOverlay](lean/AbiLean/DiscoverOverlay.lean) models two
   successful private mappings of the same descriptor from file offset
   zero. The first covers the whole object. The second replaces all
   pages after the first with a fixed writable mapping. The proof
   recovers the file offset and Linux permissions of every PT_LOAD
   byte. [DiscoverClosed.memory](lean/DiscoverClosed.lean) connects the
   verified plan to the initial memory of the relocation machine for
   every DSO segment after successful discovery. [DiscoverMemory](lean/AbiLean/DiscoverMemory.lean)
   preserves byte agreement under any common sequence of writes.
5. [DiscoverTranscript](lean/AbiLean/DiscoverTranscript.lean) checks
   every stderr byte and protection offset, and recovers the earlier
   [RELRO and call certificate](lean/AbiLean/SealCertificate.lean).
   The model continues through version checks, GOT and PLT binding,
   the two reads, calls and returns, or an earlier refusal. Relocation
   writes themselves are internal model steps.
6. The [executable checker](lean/DiscoverInspect.lean) calls
   [DiscoverExit.verify](lean/AbiLean/DiscoverExit.lean). On return it
   checks the full decimal argument on the last `exit` line as well as
   the status byte. The proof places the client at its syscall instruction
   after 19 steps, at entry plus 41, with RAX equal to 60 and RDI equal
   to that argument. [DiscoverExecution.through_exit](lean/DiscoverExact.lean)
   uses the same selected files, mapping records and ordered writes for
   this execution and the byte comparison below. Refusals have their
   own terminal checks. The client never reaches this instruction then.

## Which file bytes a read depends on

Fix a selected DSO, its mappings, a list of writes with their values
and a list of absolute byte ranges inside its load segments. For every
requested address, find the last covering write. If none exists, take
the file offset of the mapping that supplies the byte. Deduplicate the
offsets. [DiscoverFootprint](lean/AbiLean/DiscoverFootprint.lean)
handles overlapping writes and different addresses backed by the same
byte. One overwritten alias does not eliminate a second live one.

[DiscoverWindows.Verified.fetch_iff](lean/AbiLean/DiscoverWindows.lean)
proves that the final reads agree exactly when the candidate payload
agrees at every retained offset. The executable comparison has the same
criterion. For a checked memory capture, `capture_iff` applies it to
all rows of this DSO. Omitting any retained offset allows a same-length
edit that changes a read. This minimality quantifies over arbitrary
payloads, including ones that could fail ELF admission. Rerunning
discovery on a changed ELF may change the geometry, lookup decisions
or writes. The fixed-write theorem alone cannot validate that upgrade.

## Which file was mapped

[DiscoverAmbiguity.collision](lean/DiscoverAmbiguity.lean) constructs
the two different providers described above. It proves the same typed
plan and startup marks, both executions and a bidirectional transfer of
verification for **every** proposed receipt. Holding the receipt fixed
while changing only the supplied file preserves acceptance between
these two predicted reports. The theorem does not assert equal PIDs
or equal ASLR addresses across two physical launches.

[DiscoverIdentity](lean/DiscoverIdentity.lean) proves the resulting
obstruction. On an accepted receipt there is no predicate of the
receipt alone that correctly decides preservation of the old pair
for both files. For this two-file choice, a supplementary measurement
is sufficient exactly when it distinguishes them. One authentic byte
at file offset 8188 does so. There is no claim that this byte identifies
an arbitrary library. In the native series the other changed byte is
at offset 8192. The corresponding virtual offsets are 12284 and 12288.

[Retaining the opened object](ORIGIN.md) narrows the remaining trust
requirement for a controlled experiment. The trace with descriptor
annotations determines the provider key. The acquisition process
must still associate that key with an independent immutable sample.
The 24 views where a provider was found form a subset of the 26 above.

### Atomic replacement and descriptor reuse

[DiscoverHandles.opened_image](lean/AbiLean/DiscoverHandles.lean)
follows immutable bytes from a successful open to a fresh private
mapping. Publishing a new file at the same path leaves an existing
descriptor unchanged. A live mapping keeps its backing bytes even
after the descriptor closes and the same number is reused. The
theorem allows intervening successful actions, provided the descriptor
stays open until the mapping. `replay_iff` applies the exact offset
test to that mapping.

[DiscoverRename.replaced](lean/DiscoverRename.lean) supplies the
bytes from these different sources to the strict checker on the same
accepted receipt. The original descriptor and its mapping predict
(7,11). The path after publication, the reused descriptor and the
second mapping predict (6,27). A snapshot of the path collected
after the run can therefore give the wrong answer even when the
checker accepts it. The publication model treats each mapping ID as
fresh and persistent. It excludes in-place writes, unmapping and
concurrent operations. It describes an additional source of evidence.
The discovery log by itself contains no such record.

### How much information remains missing

Start with the pinned host, no preload and the disjoint provider in
the first directory. Fix a passing baseline receipt, the same path
and process context, a valid placement and a 64-bit debugger value.
The provider permits arbitrary little-endian edits to the eight bytes
in `[8188,8196)`. The two readers return unsigned 32-bit words.
Their possible pairs have exact counts for two observation contracts.

| Evidence held fixed | Constraint on the words | Possible pairs | Smallest extra measurement for this family |
| --- | --- | ---: | --- |
| Diagnostic check with parent status 123 | `(16*a + b) mod 256 = 123` | 2⁵⁶ | 56 bits, offsets 8188–8191 and 8193–8195 |
| Executable check with `exit(123)` | `(16*a + b) mod 2^32 = 123` | 2³² | 32 bits, offsets 8188–8191 |

For each first word the full argument determines the second modulo
2³². The status alone leaves 24 more bits free.
[DiscoverPayload.exact_count](lean/DiscoverPayload.lean) constructs a
bijection for each case. [DiscoverExact.any_iff](lean/DiscoverExact.lean)
bounds all successful replacement searches consistent with that
context and strict receipt on the pinned host. Editing the
eight bytes already attains every pair in the bound.
[DiscoverBits](lean/DiscoverBits.lean) proves that even a measurement
of the entire file must have at least that many possible outputs to
recover both words on this family. It constructs decoders from the
stated bytes. [DiscoverExact.bits_iff](lean/DiscoverExact.lean)
applies the bound directly to the strict checker. A measurement must
refer to the bytes actually used. The bound concerns recovery of the
pair, not counting ABI defects, checking one Boolean property or
identifying a file.

## Native evidence

The pinned environment is Linux x86-64 SysV LP64 with 4096-byte pages,
glibc 2.41, GNU ld 2.44, strace 6.13, GCC 14.2 and Clang 19.1. The
readers are C17 and C++17 with C linkage. Assembly supplies the frozen
client and data layouts. A separate untraced launch and a two-word
probe check the outcome. Each of the four builds ran 37 configurations
and reached every one of the 26 views.

| Measurement across four builds | Count |
| --- | ---: |
| Traced client processes | 148 |
| Normal returns | 76 |
| Missing file, rejected version, missing peer, missing slot | 8, 16, 24, 24 |
| Opens, including 8 cache opens | 1,932 |
| Opens returning ENOENT | 1,396 |
| DSO images and their file mappings | 528 and 1,056 |
| Version checks and successful bindings | 560 and 328 |
| Successful RELRO operations on selected objects | 428 |
| Modeled relocation words | 680 |

The [negative controls](experiments/discover_negative.py) modify
copies of captured evidence, including the order of probes, the
program header count, offsets, protections and syscall positions.
Both C17 builds reject all 42 alterations, including a change of the
raw exit argument by 256 that leaves the parent status unchanged.
Seventeen changes preserve both the length and the bytes of the
previously checked suffix. The earlier checker accepted these 17
altered prefixes. The discovery verifier rejects them.

The [two-file experiment](experiments/discover_pairs.py) runs separately
from the 148 cases. For each build, two collected traces are checked
against both providers. All 16 comparisons give the predicted result.
The native word probe identifies the diagonal of each matrix.

The [overflow experiment](experiments/discover_overflow.py) also runs
separately. The pairs (7,11) and (4294967295,139) give `exit(123)` after
32-bit arithmetic. The pair (8,251) gives `exit(379)`. The parent sees
123 in all three cases. Checking all nine combinations of traces and
files in each build accepts the 20 combinations with an equal argument
and rejects the other 16.

A [Linux file test](experiments/discover_rename.py) makes disposable
copies of the two providers in each build. An atomic replacement occurs
between opening the first file and reopening the same path. Mappings
made with the original descriptor both before and after publication
retain its bytes. The reopened descriptor gets the same number and
the new bytes. The mappings remain distinct after both closes. This
checks Linux read-only private mappings separately from the loader.
It executes no archived ELF.

Lean's kernel checks the theorems. Applying the executable checker to captured
files and comparing it with native behavior are empirical checks.

## Trust boundary and exclusions

The diagnostic language fixes the preloaded path if present, the root
directory, two ordered installation directories, the v4/v3/v2 hwcaps
attempts, the empty cache result and four system search roots on a
miss. It models descriptor 3, an implicit program header address, two
PT_LOAD segments without BSS, one effective GNU_RELRO page per object,
SysV hash and immediate binding. The supported strace spelling uses
unsigned decimal exit arguments. A negative rendering of a high bit
pattern is outside this dialect. Unsupported input is outside the
claim. This is a profile of observed glibc behavior. A different search
language, trace filter or implementation requires its own justification.

Trust remains in the original process, environment, complete capture,
association of paths and descriptors with immutable supplied bytes,
and the Linux implementation of mapping, permissions and execution.
The observer checks the reported addresses against the same ELF layouts
and syscalls. It cannot prove provenance from the path. The abbreviated
write vectors omit most of their contents. The stderr stream is captured
separately. The debugger value is unmeasured and set to zero for replay.
The executable's initial kernel mapping, segment padding, races, file
reuse by identity, cache contents, constructors that write memory and
internal loader progress remain outside the proof. GNU hash, lazy
binding, IFUNC, TLS, general C++ ABI and source semantics are open.

## Reproduce

With Lean and Lake 4.15.0, run the kernel checks from the repository root.

```sh
bash formal/experiments/discover_kernel.sh
```

CI uses `--reuse-seal` only after the previous chain succeeds.
[DiscoverAudit](lean/DiscoverAudit.lean) checks transitive dependencies
of every theorem in this stage, including generated auxiliaries.

For fresh native runs, put the native compiler ahead of Lean's bundled
compiler on PATH. Use Python with pyelftools, GNU binutils and permission
to trace the newly spawned test programs. The launcher creates a new
directory for each compiler.

```sh
out=$(mktemp -d)
bash formal/experiments/discover_replay.sh "$out/gcc" gcc
bash formal/experiments/discover_replay.sh "$out/clang" clang
```

To recheck the saved GCC evidence without executing any archived ELF,
use the following commands after the build. Repeat for Clang.

```sh
python -B -m formal.experiments.discover_compare "$out/gcc/native" --out "$out/check.json"
cmp "$out/gcc/checked.json" "$out/check.json"
python -B -m formal.experiments.discover_negative "$out/gcc/native/c17"
python -B -m formal.experiments.discover_pairs --replay "$out/gcc/pairs"
python -B -m formal.experiments.discover_overflow --replay "$out/gcc/overflow"
python -B -m formal.experiments.discover_rename --pairs "$out/gcc/pairs" --out "$out/again.json"
cmp "$out/gcc/rename.json" "$out/again.json"
```
