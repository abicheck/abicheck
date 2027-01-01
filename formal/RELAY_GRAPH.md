# Replacing a DSO that calls another DSO

For the ELF profile below, a fixed executable with two call sites has at most
**34 observable outcomes** across all supported library inventories. An actual
GNU ld executable attains all 34. A baseline that returns two words gives
**seven possible first discrepancies**. Their number depends on the
observation, the calling code and the profile. It gives no percentage of
Linux ABI or C/C++ API coverage.

The [data-owner experiment](DATA_RELOCATION.md) reuses the caller with a
different provider grammar. Its first return can be any 32-bit word even
with a single successful lookup plan. The 34-outcome bound here relies
on reading windows of the fixed caller record.

The new step beyond the direct-reader experiment is an import **inside**
a shared object. For example, the client calls `read_a` from the left
library. Its tail jump goes through the left library's PLT and GOT to
`inner_a`. A reader returns to the original client. Two libraries can use
the same local GOT offset without sharing a slot. A chain can also keep
jumping forever without growing the abstract stack.

## Three contracts

| Question | Semantic criterion | Local evidence of failure |
| --- | --- | --- |
| Can this inventory bind eagerly? | Every reachable dependency exists, every version requirement passes on its named owner and each import has a provider in scope | A path to a missing file, a failed version admission after loading, or an unsupplied name and version after admission |
| Does the replacement preserve a previous pair `(x,y)`? | The placed instruction machine returns both words, in order, on the unchanged executable | A binding failure, a cycle at the first site, a different first word, a cycle after returning x, or a different second word after returning x |
| Can deployments vary? | Every new choice binds and each possible operational result occurs in a single old choice | A binding failure or the first incompatible prefix, including the first word when the second site loops |

The first question is a binary binding contract. The last two express
behavioral requirements. A change in a returned value can be intentional
under an unchanged ABI. Source compatibility and recompilation are outside
these contracts. The client is assembler. The C++ providers use C linkage.

The new and old inventories can be arbitrary sets of whole deployments.
The third contract allows removal of alternatives. It holds vacuously for
an empty new family. A new binding failure always violates it. A loop after
returning 7 is allowed only if some old deployment also looped after 7.
An old pair (7,11) and a loop after 11 in another deployment do not suffice.
`RelaySharp.mixed_cycle` proves this case from embedded files.

## What is proved

Lean module names below are relative to [AbiLean](lean/AbiLean).

1. **Bytes and domain.** `RelayTables.relay_iff` and
   `RelayFiles.parseApp_iff` relate the reader to predicates on ELF headers,
   program headers, dynamic entries, symbol roles, versions, hash chains,
   relocation and placement bounds. `RelayFiles.domain_iff` proves that the
   inspector returns a reply exactly on `Domain`. This predicate checks the
   inventory and, on a resolved store, the caller and every reachable
   transfer. Site two is required only after a first return. Loader failures
   are valid replies. Unrecognized code on an executed path yields no
   reply. A disconnected body need not decode, even when its eager import
   must bind.
2. **Dependency graph and link.** `RelayLink.complete` characterizes binding
   failure using paths, version obligations and requests of reachable
   images. The three stages are ordered. The failing request within a stage
   can vary. `RelayFiles.resolved_iff` connects the declarative, per-location
   first-match store to the link algorithm. The immutable breadth-first
   lookup scope and the DSO relocation schedule are separate. Every
   permutation is allowed, with the executable last.
3. **Placement and writes.** `LoadedSegment.header` recovers a PT_LOAD
   header from the supplied bytes. `load_pages_disjoint` proves separation
   between owners after page rounding, including the entire p_memsz.
   `RelayAddress.packed_admissible` supplies a concrete placement.
   `Inputs.initial_bytes`, `physical_slot_iff` and `physical_partial`
   relate on-disk words, installed absolute addresses and the untouched
   suffix after a symbol error. `physical_reorder` proves equality of final
   memory on success for any admissible schedule. On failure the prefix of
   writes can depend on the schedule. Neither version admission nor file
   discovery writes the modeled slots.
4. **Two independent ways to follow a call.** The finite walker follows
   symbolic targets. Its semantic specification uses inductive finite
   paths and infinite sequences indexed by natural numbers.
   `RelayWalk.infinite_iff_cycle` gives a finite witness consisting of a
   prefix and a nonempty cycle. The instruction machine fetches using the
   placed PC, decodes jumps and reads absolute GOT words. It has no
   expected successor, target identifier or graph fuel as input.
   `transfer_pair` proves that a forwarding edge or a terminal read takes
   two provider instructions. `files_to_execution` establishes an execution
   for every admissible placement and the existence of such a placement.
5. **Reflection.** `Executed.diverges_iff` characterizes divergence by a
   live state at every finite instruction count. `Executed.exit_iff`
   characterizes finite exit. A deterministic exit fixes the time of
   the state five instructions earlier, where R12 and EAX still contain
   the two results. In an infinite suffix the saved PC distinguishes the
   two sites. `Executed.unique` recovers the whole result.
   `runs_at_iff` and `physical_inspection` prove both directions of
   correspondence on supported inputs, including every allowed schedule
   and placement. `execution_reorder` preserves the entire instruction run
   at a fixed placement.
6. **Completeness of the local evidence.** In
   [RelayLocal](lean/AbiLean/RelayLocal.lean),
   `RelayContract.placed_replacement` is the replacement theorem over
   placed runs. Given supported old and new files and a successful old pair,
   losing that pair is equivalent to a local witness in exactly one
   category. A changed first word already suffices. `local_diagnosis`
   connects the witness to the executable classifier.
   `RelayAlternatives.placed_complete` gives necessity and sufficiency for
   whole families. Different choices can have different first discrepancies.
   Negative evidence about absence from an arbitrary old family is a
   quantified proposition. No algorithm for enumerating that family is
   assumed.
7. **Bounds.** An immutable eight-byte record gives at most five windows
   for a four-byte read, including unaligned offsets. There are at most
   25 ordered pairs, three binding failures, one loop before the first
   return and five loops after a first return. The exit byte is determined
   by the pair. `RelayFiles.covers` and `representatives` prove the bound
   for each fixed executable. `RelayAlternatives.small_comparison` gives
   at most 34 representatives on each side with an exact executable
   comparison. Selection from arbitrary sets is existential.
   [RelaySharp](lean/RelaySharp.lean) proves `placed`, `minimal`,
   `every_cause` and `irredundant` for a literal client and library files.
   All 34 observations occur. Covering them takes at least 34 deterministic
   inventories. No subcatalog using the same witness meanings can drop any
   of the seven categories for the baseline (7,11). Coarser observations
   or regrouped labels change the question.

## Exact scope of the correspondence

* ELF64 little-endian, Linux x86-64 SysV, ET_EXEC plus ET_DYN, GNU ld.bfd,
  SysV hash, eager RELA JUMP_SLOT with zero addend, two PT_LOADs (RX and
  RW), embedded PT_DYNAMIC, a fixed tag grammar and a fixed interpreter.
  Every memory extent fits an 8192-byte reservation. The executable's
  reservation starts at 0x400000. The number of reachable names must fit
  the remaining low 47-bit region at two pages per name. The packing
  theorem concerns this model's address space.
* Each library has one versioned ordinary function, a SONAME base
  definition and one additional version with its absolute symbol. A
  forwarding library adds one strong versioned function import and its
  JUMP_SLOT. The ordinary function alone is available for calls. The
  executable has two such imports and no exported provider. The binder
  checks named non-base versions and searches globally for the first exact
  matching symbol key. Interposition can select a different owner.
* The inventory provides the eligible literal basenames and bytes.
  Basename equals SONAME. Every supplied file must parse. The schedule
  filters out unreachable entries and appends missing names for validation.
  Repeated reachable names fail the permutation check. The model takes
  the schedule as input. It does not derive glibc's sorting algorithm.
* The client passes the same record in RDI, saves the first EAX in R12D
  and issues the exit syscall with the low byte of `16*x+y`. A provider
  uses a signed relative E9 jump followed by FF 25 through the local PLT
  or a 32-bit read from RDI at offset 0 through 4 followed by RET.
  The abstract machine has one pending return address. An undefined
  instruction is distinct from a loop. A dependency cycle by itself
  does not imply an infinite call path.
* The proofs use an immutable image, a map of relocated words and a
  restricted instruction decoder. They share low-level byte primitives
  and parts of the decoder. The instruction semantics, loader lookup
  policy and contract are specifications. Their fidelity to Linux,
  glibc, the CPU, auxiliary headers, stable metadata, unaliased
  dynamic tables, stack validity and syscall conditions remains external.
  So do file acquisition, the compiler and the association of native
  traces with embedded arrays. No semantics for thread scheduling,
  signals, resource exhaustion or arbitrary machine code is assumed.

Path search, aliases, preload, dlopen, GNU hash, weak and hidden symbols,
version fallback, IFUNC, TLS, lazy binding, ordinary data relocations,
constructors and destructors, stack-growing calls, C++ object layout,
virtual dispatch, exceptions and source semantics remain open. Even a
complete classification of this machine says nothing by itself about
which real C/C++ programs map into it.

## Reproduce

Use Lean 4.15.0. The pure checks require no executable fixtures to run.

```sh
cd formal/lean
lake build
lake env lean RelayAudit.lean
lake env lean RelayInspect.lean
lake env lean -j1 -s 131072 RelaySharp.lean
```

`RelayAudit` checks the union of transitive axiom dependencies of all
theorems, including private declarations, in the relay modules. It allows
only propext, Classical.choice and Quot.sound. The literal certificate
uses kernel reduction. Allow several GiB for it. The certificate in the
repository is pinned. Other toolchains may change even unallocated bytes.

For independent native runs use glibc Linux on x86-64, Python with
pyelftools, GNU ld.bfd and the C/C++ drivers. From the repository root run

```sh
bash formal/experiments/relay_replay.sh /tmp/relay-gcc gcc
bash formal/experiments/relay_replay.sh /tmp/relay-clang clang
```

Use fresh directories. The script runs the earlier dependency and window
experiments, the 16 relay cases in both languages, the inspector and
unsupported-input controls. It checks equality of the generated C17 and
C++17 certificates within a compiler and verifies both the full replies
and the sharp bound in Lean. To check a deployment directly run

```sh
cd formal/lean
d=/tmp/relay-gcc/relays/c17
lake env lean --run RelayInspect.lean -- "$d/client" \
  "$d/basic/libleaf.so.1" "$d/basic/libshared.so.1" \
  "$d/basic/libright.so.1" "$d/basic/libleft.so.1"
```

The native runner checks the frozen client hash, load and version-check
order, binding trace and exit or failure. It reconstructs return values
from actual bindings and independent ELF reads. The unchanged client
exposes only the exit byte. Binding logs do not directly measure writes
to GOT memory. A bounded timeout provides a native observation of no
exit within the interval. Infinite execution is proved from bytes in the
model. The controls only read mutated ELF files as data.

| Native case | Check |
| --- | --- |
| basic, changed | (7,11) exits 123, changing only the shared reader gives (11,11) and exit 187 |
| chain, interpose | Multiple tail transfers and a winner outside the named version owner |
| missingDependency, wrongVersion, missingSymbol | The three different admission and lookup stages |
| unused, unusedFailure, unusedCycle | Eager binding applies to reachable libraries even when the function is never called |
| cycleFirst, cycleSecond and four variants | A loop before any return and a loop after each of the five first words |

The CI language jobs collect fresh traces and generate certificates. The
Lean job checks the pinned certificate. The local replay also checks the
newly generated certificates.
