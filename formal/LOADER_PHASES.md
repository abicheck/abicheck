# What a post-binding snapshot proves

When an unchanged client calls into a replacement library, some addresses
in `PT_DYNAMIC` have already changed. On glibc 2.41 a two-provider
example changed **21 dynamic words** before entry. The executable's
`DT_DEBUG` identified the debugger rendezvous. Each of four DSOs had
five adjusted pointers. Checking the captured tables against the raw ELF
without accounting for these changes would reject an ordinary working
replacement.

This profile extends [live table reads](LIVE_RELOCATION.md) in two ways.
Startup writes become part of the caller's memory. The binding loop
can reuse cached records and visit the other tables at chosen steps.
A separate theorem relates the bytes in a saved observation to a
complete modeled post-binding state on its file-backed ranges.

## Contract

Keep the original [binary deployment](OWNER_SELECTION.md). The executable
and two PIC readers stay fixed. One data DSO is required. One additional
DSO may already be earlier in lookup scope. The model uses a fixed search
map, eager binding, the SysV hash, explicit strong version requests and
ELF64 RELA. A missing dependency, a missing version, either missing name,
a fault in either reader and a pair of returns remain distinct outcomes.

[PhaseFiles.Selected](lean/AbiLean/PhaseFiles.lean) defines the domain
before executing any relocation. A successful file selection must satisfy
the original ELF and instruction grammar and the following constraints.

* Each dynamic segment and table is inside the object's reserved range,
  apart from that object's relocation destinations. Other tables do not
  overlap the dynamic segment. For providers the segment ends at or before
  offset 8192. Abutting half-open ranges are allowed.
* The affected 64-bit values fit. An adjusted `DT_DEBUG` starts at zero.
  The main client has zero bias. Each DSO has its own load bias.
* The correspondence theorems additionally require
  [Placed](lean/AbiLean/OwnerPlacement.lean). It separates the executable,
  both readers and the provider ranges. For a single provider, the extra
  region is reserved but unused. The capture verifier checks placement.

`PhaseFiles.parse_iff` proves both directions from the executable file
recognizer to these file conditions. The first matching basename wins.
A missing required file is a modeled refusal with no initialization trace.
A chosen input outside the profile has no verdict. An unused later
candidate can contain arbitrary bytes.

## From pointer adjustment to a return

| Stage | What Lean checks |
| --- | --- |
| Read and adjust | [PhaseTagRows](lean/AbiLean/PhaseTagRows.lean) locates each value word at row offset 8. [PhaseTags](lean/AbiLean/PhaseTags.lean) reads mapped tags, installs the updates and proves that fresh reads normalize to the original image. |
| Combine images | [PhaseFrame](lean/AbiLean/PhaseFrame.lean) proves separation across images and protection of the other tables and legal data operands. [PhaseCache](lean/AbiLean/PhaseCache.lean) fills the cache from the adjusted memory. |
| Revisit tables | [PhaseData](lean/AbiLean/PhaseData.lean) decodes the active objects. [PhaseSchedule](lean/AbiLean/PhaseSchedule.lean) checks the exact windows used at each index against the preceding writes. |
| Execute | [PhaseLoop](lean/AbiLean/PhaseLoop.lean) chooses each store and the stop from the indexed decoder. [PhaseMachine](lean/AbiLean/PhaseMachine.lean) proves equivalence to its executable driver. Nine rounds suffice for up to eight relocations and a final test. |
| Call and return | [PhaseCPU](lean/AbiLean/PhaseCPU.lean) and [PhaseStop](lean/AbiLean/PhaseStop.lean) use the concatenated startup and relocation writes in the caller's data memory. Instruction fetch still uses the fixed ELF images. Both relocation and the ready caller terminate in this profile. |
| Compare releases | [PhaseCertificate](lean/AbiLean/PhaseCertificate.lean) proves the trace and report projection in both directions, domain coverage, report invariance and both loss equivalences. |

### Dynamic values

The address adjustment policy reflects the tags in these fixtures.

| Image | Affected value | Runtime value |
| --- | --- | --- |
| Main executable | `DT_DEBUG` | supplied rendezvous address |
| DSO | `DT_HASH`, `DT_STRTAB`, `DT_SYMTAB`, `DT_VERSYM`, nonzero `DT_RELA` | link-time value plus the object's bias |
| Either | remaining tags in this profile, including version definitions and needs | original value |

The inverse consumes current memory, the base and the debugger parameter.
An unexpected debugger address or subtraction underflow fails decoding.
The proof also accounts for the keys, null terminator and padding.
The observed debugger address is a measurement, with no assumption about
the contents of the object at that address.

### Last use and last writer

The cache fill reads all tables. The ordinary policy then uses the
cached first plan inputs at index zero. The second initializer revisits
the required provider. Each named reader binding revisits the consumer
and candidate providers. Optional extra initializers revisit the earlier
provider. The two client bindings revisit the client and readers.
A policy selects whole objects at an index. It does not describe the
individual loads in a particular glibc build.

For arbitrary byte windows with **prescribed** preceding writes,
[PhaseLast.last_iff](lean/AbiLean/PhaseLast.lean) needs only the last
covering writer of each queried byte. A write after the last use is
irrelevant. A temporary change restored before the next read can pass.
On failure the checker identifies the first query, least differing offset
and exact preceding write occurrence, including duplicate writes.
`PhaseSchedule.exact_iff` lifts the test to complete fetches for the
mapped ELF tables. The criterion concerns equality of the bytes read.
A different byte need not change a selected symbol or client behavior.

On the guarded domain the local separation test suffices for every
visit policy. It permits every permutation of a successful plan.
A refusal retains a fixed prefix of zero, two or three **relocation**
writes, in addition to any initialization before version and name checks.
The order of startup writes in the model is a reference order. The
observed glibc order at a refusal is not established by a snapshot.

[PhaseRefinement.erase_iff](lean/AbiLean/PhaseRefinement.lean) compares
the two execution relations. On the new domain, dropping the startup
stores yields exactly the traces of the earlier full-read model at the
same relocation order. The equivalence retains individual writes,
stop status, partial failure prefixes and the final report.

### Client observations

`PhaseCertificate.coverage` characterizes the accepted deployments by
a unique trace and report at fixed placement, debugger address, order,
visit policy and page mode. `invariant` preserves the report across
admitted choices. `pair_loss` and `exit_loss` require a successful old
run and give necessary and sufficient local witnesses in their respective
catalogs. [PhaseMinimum](lean/PhaseMinimum.lean) proves that the 30
pair diagnoses and 23 exit diagnoses remain irredundant with their
specified meanings. Each possible pair of 32-bit returns has an editable
file witness that works across the permitted choices with open pages.

[PhaseRealized](lean/PhaseRealized.lean) checks the pinned deployments
and the adjacent-table example in all nine page modes. It retains
the earlier impossibility of recovering address sharing from events
alone. C++17 readers have C linkage. The result does not transfer
automatically to C++ virtual dispatch or the source API.

### Alternative deployments

[PhaseChoices](lean/AbiLean/PhaseChoices.lean) keeps the client fixed
and allows two nonempty sets of admitted deployments. A choice fixes
the directory map, earlier provider, page mode, placement, debugger
pointer, order and cache policy for **both** calls. The sets may be
infinite. A successful return promises the ordered pair and exit code.

* If every old deployment returned the promised result, one new
  deployment with a local loss witness is necessary and sufficient to
  break the guarantee.
* If some old deployment returned that result, losing the possibility
  of this outcome requires a local loss witness for **each** new
  deployment. This condition is also sufficient. The witnesses may
  have different categories. For an infinite choice set this theorem
  entails no finite search bound.

These alternatives describe deployment uncertainty. They contain no
thread scheduler and make no fairness claim.

## From a binary receipt to a certificate

A small [constructor](experiments/phase_snapshot.c) runs in a fresh copy
of the frozen client with an extra observer last in the preload list.
It records the debugger address and uses `dl_iterate_phdr` to enumerate
the named test objects. Each nonempty file-backed `PT_LOAD` contributes
a role ID, bias, link address, byte count and its bytes. The integers are
unsigned 64-bit little-endian. The observer limits each range to 16 KiB.

1. [PhaseWire.decode_iff](lean/AbiLean/PhaseWire.lean) proves that a
   successful parse is equivalent to an exact encoding of the complete
   input. This checks the header and every role, base and length.
2. [PhaseCapture.check_iff](lean/AbiLean/PhaseCapture.lean) proves exact
   multiplicity of every required range and equality of every byte with
   relocated memory. Record order does not matter. Duplicate or missing
   ranges cannot silently replace each other.
3. [PhaseProof.verify_iff](lean/AbiLean/PhaseProof.lean) combines placement,
   selected ELF files, initialization, relocation, ready status, the call
   relation and the raw capture. The executable obtains a report by
   projection. The theorem connects that report to execution on the
   actual modeled writes. A pre-call refusal cannot pass this verifier.
4. [PhaseDelta](lean/AbiLean/PhaseDelta.lean) justifies comparing final
   words by address. [PhaseLimits.orders_iff](lean/AbiLean/PhaseLimits.lean)
   proves that the compatible relocation lists are **exactly** the
   permutations of the observed model run's list. `no_recovery` rules
   out reconstructing a unique order even given the ELF files, bases,
   debugger pointer, complete capture and client report. This quantifies
   over the model's successful orders. A real loader can impose stricter
   scheduling constraints.

[PhaseExists.stream](lean/AbiLean/PhaseExists.lean) constructs a full
modeled byte stream using the actual segment bounds and post-state.
[PhaseTotal.returns_iff](lean/PhaseTotal.lean) proves that for a placed
deployment, a 64-bit debugger value and a report with a return, the
execution exists exactly when some stream verifies for that report.
For each of the 2⁶⁴ pairs there is a file selection that works for all
admitted bases and debugger addresses. Once these are fixed, **one**
modeled stream works for every order and cache policy. Existence in the
model does not imply that a given stream came from Linux.

## Linux evidence

The experiments used GCC 14.2, Clang 19.1, C17 and C++17, binutils 2.44,
glibc 2.41 and 4096-byte pages. For each combination there were 14
successful earlier configurations plus the adjacent control. The ten
known pre-entry refusals per combination were skipped by the observer.
The [live replay](LIVE_RELOCATION.md#native-evidence-and-trust) covers
their client outcomes separately.

| Quantity across four builds | Count |
| --- | ---: |
| Captures before entry | 60 |
| Single-provider and two-provider captures | 24 and 36 |
| Image observations, including repeated files | 276 |
| File-backed bytes checked | 1,082,048 |
| DSO pointer adjustments and client debugger values | 1,080 and 60 |
| Relocation words checked | 432 |

The 60 cases are the linked subset of the previous 100 deployments.
The counts give no fraction of the full ABI or API. Two observations
of one binary can have different addresses. The number of changed bytes
can therefore vary with ASLR. A normal client run, a two-word probe and
an instrumented run have separate processes. The ordinary loader log
provides binding winners. The instrumented memory independently shows
the resulting addresses. The comparison checks the result of following
both pointer chains against the two-word probe and the exit code.

## Reproduce

From the repository root with Lean and Lake 4.15.0, check the kernel
proofs without executing any native fixtures.

```sh
bash formal/experiments/phase_kernel.sh
```

Only pass `--reuse-live` after a successful `live_kernel.sh` in the same
build directory. [PhaseAudit](lean/PhaseAudit.lean) checks the transitive
dependencies of the new theorem declarations against `propext`,
`Classical.choice` and `Quot.sound`. This audit concerns the theorems.
The compiler campaigns run the proved functions through the Lean CLI.
Their individual byte comparisons are replay results.

For fresh Linux x86-64 experiments use the tools listed above, Python
with pyelftools, GCC with G++, Clang with Clang++, GNU as and ld.bfd.
Place the native compiler directory before Lean's bundled Clang on PATH.

```sh
gcc_out=$(mktemp -d)
clang_out=$(mktemp -d)
bash formal/experiments/phase_replay.sh "$gcc_out" gcc
bash formal/experiments/phase_replay.sh "$clang_out" clang
```

For archived files, build `AbiLean.PhaseLimits` in `formal/lean` first.
The following commands do not execute the archived binaries.

```sh
python -B -m formal.experiments.phase_compare "$gcc_out" --out "$gcc_out/rechecked.json"
python -B -m formal.experiments.phase_controls "$gcc_out"
```

[Controls](experiments/phase_controls.py) reverse the segment order
and damage one property at a time. CI runs the pinned kernel proofs
and the compiler matrix checks the native snapshots with Python.
The complete CLI comparison is a separate replay.

## What remains trusted

* The constructor, compiler, linker, debugger pointer, interface to
  `dl_iterate_phdr`, input capture, file identity, CLI I/O and execution
  of compiled checks are outside the proof. A consistent byte stream
  alone cannot establish its provenance.
* The snapshot CLI receives the selected provider. It does not measure
  directory search. The general search theorem uses the prescribed map.
* The captured projection excludes BSS tails, loader-private memory,
  the observer itself, page permissions and intermediate states.
  These runs use open pages. Constructor effects, changes to scope due
  to instrumentation, actual RELRO transitions and post-entry mutation
  require separate evidence.
* Equivalence to glibc's actual lookup code, per-read timing and internal
  writes remains open. A separate [ordered replay](STARTUP_EVENTS.md)
  captures version checks, binding diagnostics and protection operations
  through a refusal or the end of initialization. It leaves the internal
  store and cache schedule open. Generic GNU hash,
  default versions, IFUNC, TLS, lazy binding and concurrency are outside
  this contract.
