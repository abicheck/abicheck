# Two readers of one shared data library

A client can resolve both function names, call both functions and still
observe a change from **one edited byte**. The two pointers can select
overlapping words in one DSO. Treating each return independently would
also predict pairs that no replacement can produce.

The Linux x86-64 experiment fixes an ET_EXEC and two position-independent
readers. Each reader imports a versioned pointer from the same data
library. The client calls `read_a` then `read_b` and exits with
`(16 * x + y) % 256`, where `x` and `y` are their 32-bit results. This
extends the [page access model](PAGE_ACCESS.md) to a second read whose
result can vary and whose failure can expose the first result.

For two possible data providers, see [which library supplies each read](OWNER_SELECTION.md).
There the loader chooses each definition separately. Offsets alone
no longer tell us how many bytes the two operands share.

The counts depend on what the client or tester observes.

| Question | Result | Scope |
| --- | --- | --- |
| How many distinct return pairs can replacements produce? | 2³² through 2⁶⁴, depending on overlap | Fixed pointer targets and a certified editable file |
| How many local diagnoses cover loss of an old successful run? | 30 for the pair, 23 for the exit | The specified witness meanings, all necessary on the pinned host |
| How many modes distinguish all possible event sets? | 2 | Exact minimum on the pinned host, comparing full observations |
| How many observations must a complete test set preserve if it hides fault addresses? | 2⁶⁴ + 8 × 2³² + 14 | Exact minimum on the pinned host, counting one candidate and one mode per selection |

These results concern a deployed binary and a particular observation
contract. They provide no percentage of C or C++ ABI or API coverage.

## One edit affects both calls

In the `overlap` fixture, offsets 12284 and 12286 from the owner's base
select the two little-endian words. The first word uses bytes 0–3 of
the six below. The second uses bytes 2–5. File offset 8190 is byte 2
of the first word and byte 0 of the second.

| File | Six bytes in address order | First result | Second result | Exit |
| --- | --- | ---: | ---: | ---: |
| `overlap` | `07 00 00 00 0b 00` | 7 | 720896 | 112 |
| `overlapEdit` | `07 00 01 00 0b 00` | 65543 | 720897 | 113 |

[AliasWitness.shared_change](lean/AliasRealized.lean) proves that the
complete files differ by this one byte, both runs give the listed
results with open pages at every permitted placement, and
**(7, 720897) is impossible** at these two offsets. The shared byte
must be zero for the first word to be 7 and one for the second to be
720897.

A different example shows what a successful run can conceal.
`equal` and `same` both return (7, 7). In the former, both pointers
select offset 12284. In the latter, the second selects 12288. Protect
the page starting at 12288 and only the latter can fault in the
second call after returning 7. The theorem `hidden_fault` in the
same file separates their sets of possible events.

## From file bytes to an observation

The host contains the executable and both named reader DSOs. A candidate
is either the named data DSO or its absence. A mode sets each of the
owner's pages `[8192, 12288)` and `[12288, 16384)` to readable, protected
or unmapped. This policy takes effect after eager binding and stays
fixed throughout both calls. Hold it constant when attributing a change
to a file alone.

| Step | Checked statement |
| --- | --- |
| File grammar | [AliasFiles](lean/AbiLean/AliasFiles.lean) proves `parseBase_iff` and `parseData_iff`. [AliasTables](lean/AbiLean/AliasTables.lean) checks the ELF64 dynamic tables, SysV hash paths, GNU versions, two strong pointer exports at 8192 and 8200, and two RELATIVE records. Their addends select four writable mapped bytes each, starting between 8208 and 16380 inclusive. [PageImage](lean/AbiLean/PageImage.lean) accounts for file bytes and zeros up to the segment's memory size. |
| Resolution | [AliasLink.report](lean/AbiLean/AliasLink.lean) derives the result for the declared eager schedule. The two dependency paths lead to one owner. The loader checks the version and resolves the right reader's `peer` before the left reader's `slot`. If both names are missing, `peer` fails first. [AliasCertificate.stops_iff](lean/AbiLean/AliasCertificate.lean) records the successfully resolved prefix of symbol requests. |
| Placement | [AliasPlacement.install_iff](lean/AbiLean/AliasPlacement.lean) connects the plan to six disjoint eight-byte writes, two each of RELATIVE, GLOB_DAT and JUMP_SLOT. [PagePlacement.Placed](lean/AbiLean/PagePlacement.lean) requires separate page-aligned image ranges below 2⁴⁷. The pointer slots stay disjoint even when the selected words overlap. |
| Instructions | [AliasCPU](lean/AbiLean/AliasCPU.lean) checks the first return at step 7, the second at step 15 with the first word saved in R12, and exit at step 20. A fault requires a reached MOV, the first denied byte and a stopped instruction. A second-call fault also requires the first return. [AliasExecution](lean/AbiLean/AliasExecution.lean) proves `all_orders`, `runs_iff` and `no_divergence` for the installed profile. |
| Coverage | [AliasModel.inspect_iff](lean/AbiLean/AliasAgreement.lean) relates the executable inspector to `AliasModel.Seen`. [`AliasCertificate.projection` and `coverage`](lean/AbiLean/AliasCertificate.lean) connect this relation to loader refusal or machine execution. For each admissible placement and mode, domain membership is equivalent to existence of a unique event. |

The full event normalizes the fault PC relative to the reader entry and
the denied address relative to the owner. It retains the call, the
zero-based index in the load and the reason. A file outside the grammar
produces no verdict. The absent owner is a supported dependency failure.

## Exact number of return pairs

[AliasBytes.joint_iff](lean/AbiLean/AliasBytes.lean) handles arbitrary
widths and either address order. Two values can be read from one byte
map exactly when each fits its width and the two encodings agree at
every shared address. The construction `place` writes the union and
leaves all other addresses alone.

[AliasCount](lean/AbiLean/AliasCount.lean) removes any gap between the
ranges and packs the distinct bytes in address order. The proofs
`recover` and `code_decode` establish both inverse laws. For four-byte
reads with starting addresses `p` and `q`, the union contains
`4 + min(4, abs(p - q))` bytes.

| Distance in bytes | Shared bytes | Distinct pairs | Pinned editable file |
| ---: | ---: | ---: | --- |
| 0 | 4 | 2³² | `equal` |
| 1 | 3 | 2⁴⁰ | `second3` |
| 2 | 2 | 2⁴⁸ | `overlap` |
| 3 | 1 | 2⁵⁶ | `second1` |
| 4 | 0 | 2⁶⁴ | `disjoint` |

The upper bound applies even to zero-filled bytes and successful runs
under a restrictive policy. To attain it with real file replacements,
[AliasEdit.Room](lean/AbiLean/AliasEdit.lean) requires both ranges to be
file-backed in one writable segment beyond a cut separating them from
the consumed metadata. `replace` edits their union, preserves the
definitions and relocation targets, and proves the new file still
parses. A zero-filled tail alone does not supply this freedom.

[AliasReach.reachable_iff](lean/AbiLean/AliasReach.lean) lifts the
memory criterion to raw candidates when one such linked seed exists.
The same replacement must work with open pages at every permitted
placement. [AliasWitness.sharp](lean/AliasSharp.lean) checks all five
distances above at `p = 12284`, `q = 12284 + distance` with a cut at
file offset 4096. The proof constructs a representative for each pair
symbolically. Running 2⁶⁴ native tests is unnecessary.

## Which changes break the contract?

Given an old successful execution and a supported replacement,
[AliasCertificate](lean/AbiLean/AliasCertificate.lean) proves both
directions of `pair_loss` and `exit_loss`. The old and new placements
and modes can differ. Each loss has a unique label under these rules.

| First applicable diagnosis | Pair labels | Exit labels |
| --- | ---: | ---: |
| Owner absent, version unavailable, missing `peer`, missing `slot` | 4 | 4 |
| First slot read at `read_a+7`, two denial reasons | 2 | 2 |
| First operand at `read_a+10`, four indices and two reasons | 8 | 8 |
| Second operand at `read_b+10`, four indices and two reasons | 8 | 8 |
| Both returned, first differing byte of the first differing word | 8 | — |
| Both returned, change in the combined low bits | — | 1 |
| **Total** | **30** | **23** |

Both pointer slots share a page. A denial stops the first slot read
at byte zero. A fault on the second operand takes priority over any
change in the first returned word. On two successful calls,
[AliasContract](lean/AbiLean/AliasContract.lean) compares the first
word before the second, then chooses the lowest differing byte index in
that word. [AliasSharp](lean/AliasSharp.lean) proves `realized`,
`necessary`, `exit_realized` and `exit_necessary` from the pinned
`disjoint` baseline (7, 11), exit 123. The lower bounds concern these
specific witness predicates. Other taxonomies can group them differently.

[AliasExit.hidden_iff](lean/AbiLean/AliasExit.lean) characterizes a
changed pair with unchanged exit. Only `x % 16` and `y % 256` contribute
to the exit byte. For example, (7, 11) and (8, 251) both yield 123.
For exact aliases the exit is `17 * x % 256`. Multiplication by 241
recovers the low byte modulo 256. With an editable seed,
`AliasCertificate.all_statuses` proves that all 256 exits are attainable
at every overlap. For any chosen exit, `cancellation_iff` proves that
both contributing low parts can change while preserving that exit
exactly when `p ≠ q`.

## How many modes must be tested?

[AliasModes](lean/AbiLean/AliasModes.lean) reduces the nine policies to
five by dropping the last page's choice whenever the slot page is
denied. An admitted installation has exactly one event on loader
failure, three if both words stay on the slot page, and five if at least
one reaches the last page. `exact_minimum` uses one canonical replay
mode per distinct event. Use open pages for successful returns and
binding failures. For a fault, deny just the failed page with its
observed reason.

[AliasCertificate.inclusion_loss](lean/AbiLean/AliasCertificate.lean)
proves that one old event and a different new event in its replay
mode certify the loss of that possibility across **all** new modes.
`equivalence` reduces equality of full event sets to pointwise
agreement in the five modes.

To **infer** all possible outcomes of an admitted candidate, two full
observations suffice. Open both pages, then protect just the last page.
[AliasProbes.reconstruct](lean/AbiLean/AliasProbes.lean) computes the
outcome in every mode from these two observations. Blocking the slot
page always gives the first slot fault after a successful binding.
Unmapping the last page changes only the reason if protecting it caused
a fault. The theorem `preservation` characterizes inclusion of the old
event set in the new one. The open runs must agree. If protecting the
last page changed the old outcome, the protected runs must also agree.
This allows a new possible fault.

[AliasWitness.strict](lean/AliasRealized.lean) proves that `same`
preserves every possibility of `equal` and adds second-call faults.
`blind` fixes `same` as the reference. For **any** single mode, some
candidate agrees there and loses a reference event. In the open mode
it is `equal`. In every other mode it is `disjoint`, whose second
result with open pages is 11 instead of 7. Thus `probe_minimum` shows
that two modes are necessary and sufficient for comparing the full sets
by agreement on a fixed list of modes. Exhibiting every outcome can
still take five runs per candidate.

## How many observations must be retained?

[AliasViews](lean/AbiLean/AliasViews.lean) counts a separate observation
that hides the relative data address. It retains the failure stage,
the faulting call, instruction offset, index, reason and any completed
first return. Success retains both words and the determined exit.
The bound for any host is **2⁶⁴ + 8 × 2³² + 14**.

Why retain the first return? In [masked_first](lean/AliasRealized.lean),
`disjoint` and `masked` both exit with 123. Protect the last page and
both fault on the same instruction, address and byte. By then the
first call has returned 7 in one run and 23 in the other.

* The disjoint seed supplies all 2⁶⁴ successful pairs.
* A second-call fault retains one of 2³² first results for each of
  four indices and two reasons. [AliasBasis.all_second](lean/AbiLean/AliasBasis.lean)
  uses the seeds at distances 1 through 4 to vary that first result
  freely.
* Four loader outcomes and ten first-call faults supply the remaining 14.

[`AliasWitness.onto` and `minimum`](lean/AliasSharp.lean) prove that the
pinned host reaches every code and needs that many candidate-mode
selections to cover the whole domain. This count uses one mode per
selection. It does not establish a minimum number of distinct files
when each file can be reused across modes.

## Reproduce

From the repository root with Lean 4.15.0, run the kernel checks.

```sh
bash formal/experiments/alias_kernel.sh
```

This checks the library proofs, inspector, pinned complete ELF inputs
in [AliasWitness](lean/AliasWitness.lean) and [AliasEdges](lean/AliasEdges.lean),
their [consequences](lean/AliasRealized.lean), [sharp bounds](lean/AliasSharp.lean)
and the [axiom audit](lean/AliasAudit.lean). It executes no native
fixture. The kernel evaluates literal inputs in batches of at most
three candidates.

For fresh runs use Linux x86-64, 4096-byte pages, glibc, GNU ld.bfd,
Python with pyelftools and matching C and C++ drivers. Set `PYTHON`
to select an interpreter. Use separate output directories.

```sh
bash formal/experiments/alias_replay.sh "$(mktemp -d)" gcc
bash formal/experiments/alias_replay.sh "$(mktemp -d)" clang
```

[alias_reads](experiments/alias_reads.py) builds 16 main fixtures and
four odd-index crossings per language. The original client and a
separate register probe run with open pages. Loader logs check
version and binding order. After a successful link an auxiliary
RTLD_NOW probe applies the page policy with `mprotect` or `munmap`,
records the first result before the second call, and reports the
signal code, fault address and RIP on a fault. The probe calls the
same readers. The original ET_EXEC runs only under normal permissions.

Across C17 and C++17 with GCC 14.2 and Clang 19.1, glibc 2.41 and
binutils 2.44, [AliasInspect](lean/AliasInspect.lean) matched 400
mode predictions. Of these, 76 returned both words and 224 faulted,
including 64 second-call faults. The other 100 predictions repeat
20 pre-call loader failures across five modes. The signal probe
does not run for a failed binding. [alias_witness](experiments/alias_witness.py)
generates Lean literals from file bytes and native receipts independently
of CLI predictions. The replay compares C17 and C++17 certificates
within each compiler and checks the fresh certificates in Lean.

[alias_combined](experiments/alias_combined.py) rebuilds the fixtures,
denies the data page before the slot page when both are denied, and
exercises all nine policies on the 15 linked cases per build. With
`--check-lean`, the inspector's `--predict` path evaluates only the
open and protected-data modes, then reconstructs the nine events.
This comparison includes 540 fresh runs of the signal probe across
the four builds. It tests the two-mode criterion on those cases.

[alias_controls](experiments/alias_controls.py) first checks the clean
`disjoint` input. It then asks the inspector to reject a collision
between relocation targets, a second word past the mapping, a duplicate
export name and a different second-reader instruction. The 16 edited
inputs across four builds are only parsed. They are outside the profile
and contribute no additional loader or execution outcomes.

[alias_exits](experiments/alias_exits.py) separately checks every exit
under normal permissions. It edits four through eight bytes starting
at file offset 8188. For each language and compiler, 1280 uniform
patterns exercise all exits at the five distances. Another 1024
patterns change both low parts at distances 1–4 while preserving each
exit. Across the four builds the client and probe checked 9216
installations. The compact `exits/receipt.json` records hashes and
sample values. This sweep samples the constructive theorem on Linux.

## Trust and limits

The proofs quantify over the declared ELF, graph, page and instruction
relations. There is no verified translation from arbitrary C or C++
to these bytes, or from all Linux executions to those relations.
Native evidence depends on the compiler, loader, kernel, hardware
fault ordering, probes and coordinate normalization. Signals are
terminal observations. The model excludes retries, concurrent changes
to memory or page permissions, and mutation between the two reads.

The model reads a snapshot of the dynamic metadata before applying
relocations. The grammar does not rule out every overlap between
metadata and relocation slots. It cannot justify a real loader that
rereads a table after overwriting it. The proof of independence from
write order applies after successful lookup.

The grammar fixes the dependency graph, eager lookup schedule, strong
versioned imports and reader instruction shapes. General file search,
interposition, weak symbols, lazy binding, TLS, COPY relocations,
IFUNC and constructors remain outside it. A different instruction
sequence may require a new proof. Unaligned reads describe emitted
x86-64 instructions. Their behavior does not establish defined source
dereferences. The C++17 readers use C linkage. Rebuilding clients,
source API compatibility, virtual dispatch and exceptions require
separate arguments. See the [expansion plan](../docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64)
and the [limits of finite evidence](DSO_SCOPE.md#limits-of-finite-evidence).
