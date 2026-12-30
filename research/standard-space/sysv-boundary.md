# SysV ABI boundary and evidence audit

This audit models an already-built C or C++ consumer on Linux x86-64
SysV LP64 with ELF shared providers and the Itanium C++ ABI. A replacement
can fail admission when it belongs to another architecture. The old
consumer and its deployment context are held fixed during the comparison.
A consumer's address observation is relative to an object, subobject or
symbol identity. ASLR-dependent absolute addresses are outside that
observation.

## Boundary model in Lean

| Operation | Distinct observations | Specification anchors |
| --- | --- | --- |
| Load an image | ELF image, dependency closure, mandatory version admission | ELF gABI ELF header and dynamic linking, GNU symbol version requirements |
| Bind a symbol | Lookup name, binding version, definition identity, symbol kind | ELF gABI symbol table, GNU symbol versions, Itanium C++ §5.1 |
| Access storage | Address, extent, alignment, representation, alias identity, TLS address and initialization before first access | AMD64 psABI §3.1 and §3.2, ELF TLS, Itanium C++ §2.1–2.4 |
| Transfer a call | Arguments, result, stack, variadic state, callee-saved registers, machine control state | AMD64 psABI §3.2.1–3.2.3 and §3.5.7, Itanium C++ §3.1 |
| Follow class tables | Virtual slot, adjustment, construction table, member pointer | Itanium C++ §2.3–2.6 and §3.2 |
| Run a protocol | Lifetime, array cookie, guard, RTTI, unwind, callback | Itanium C++ §2.7, §2.9 and §3.3, Itanium exception ABI, declared callback contract |
| Use a compiled value | A value embedded by the consumer, such as an enumerator used across the boundary | C and C++ constant semantics and the provider's public contract |

The [Lean model](../../formal/lean/AbiLean/SysvBoundary.lean) has seven
operations and 30 slots. A request carries a slot and arbitrary input.
The reply can record success, refusal or an observed value. The provider
sees the preceding requests and replies. The same consumer continues
from the reply it actually receives. This permits stateful protocols,
arbitrary input sizes and arbitrary finite execution lengths.

For any two model providers and any finite consumer execution with
different outcomes, Lean proves there is a **first differing contact**
after a shared prefix. That contact belongs to one of the 30 slots and
one of the seven operations. Agreement on the contacts preserves the
consumer's result. Every slot can vary independently in the model.
These theorems give an upper bound on the **kinds of observation in this
projection**. For an unrestricted response function, Lean constructs a
defect at an untested argument of one slot for any finite set of test
arguments. Bounding tests requires further constraints on providers and
the faults under consideration.

Lean now gives a sufficient condition for a finite generator. Partition
the complete contact contexts, including histories, into an enumerated set
of keys and choose one representative per key. For each build, prove that
every context has the same observation as its representative. If the two
builds agree at those representatives, all finite consumer results agree.
The machine simulation theorem gives the other proof obligation: each
concrete step must produce the projected reply and preserve the relation
between the resulting machine state and the extended history.

The proof takes the ABI projection as input. A proof covering every
valid C/C++ program would also need a refinement from compiler and
loader execution to this projection, including handwritten assembly,
target extensions and modeled runtime contracts. For unbounded execution,
the first-contact result applies to each finite prefix. It supplies no
decision procedure for eventual termination or equivalence. [P0 rule inventory](../../docs/contribute/plans/abiforge-abi-inventory.md)

## Crosswalk and minimum evidence

[The evidence table](sysv-boundary-evidence.csv) contains a row for each
of the **186 original fixtures plus 18 added native witnesses**. Every
one of the 30 model slots has at least one witness mapped to it. A row
uses the primary observable part of the operation. A composed fixture
can exercise other parts as well. The Lean check proves exact agreement
with the original 186 names, unique names across both sets, and
at least one assigned witness per slot.

For the original corpus, the table preserves the measured minimal
profiles from the [two-build inventory](two-build-evidence.json). The
ELF for each side is implicit in side-specific profiles. Alternative
profiles and minima per subcase stay visible. For example, old headers
and new DWARF are a different profile from DWARF on both sides. The
`condition_levels` column shows the highest level within each recorded
alternative. It can list several levels across subcases. A verified
symbol-table companion is L0 evidence for symbol facts. A full DWARF
companion contributes L1. The `native_fixture_floor` is a historical
witness label. It does not replace the measured checker minimum.

The [L2 blocker ledger](sysv-l2-blockers.csv) records the observation
missing at L2 for the remaining 38 artifact-diagnostic fixtures. The
23 vector rows use paired headers and effective target settings from the
build records. A target attribute in a header can override the build
defaults for some features while leaving others, including the vector
width, to those defaults. The other 15 rows use the paired source
bodies and their build context for path-sensitive facts. Each ledger row
links back to its measured profile and receipt in the JSON audit. These
floors apply to the current diagnostic and the profiles measured for
each fixture. A new binary or source extractor can establish a different
floor by reproducing both the full diagnostic and the preserving control.

For the 38 contextual fixtures, the indicated L0, L4 or L4+L5 level
locates the condition. The `external_fact` column records the extra
deployment observation needed to decide it. The same two builds can
be compatible or breaking across these contexts.

The [existence audit](sysv-contextual-existence-audit.md) gives a breaking
scenario for each of the 42 conditional rows, including the four added
boundary cases. It records which scenarios can be derived statically for
the chosen context and which have only been established by native replay.

| Added observable change | Smallest demonstrated inputs for the ABI finding or control |
| --- | --- |
| Incompatible ELF target, disappearance of a required export, split exported data alias, changed exported extent, ABI-tag or inline namespace linkage | L0 for the findings in these fixtures |
| New dependency unavailable at deployment | L0 finds `DT_NEEDED` drift. The verdict also needs the actual loader closure |
| Changed value embedded by a C or C++ consumer | L0+L1 DWARF or L0+L2 headers finds the enum-value change. The deployment verdict also needs the consumer's use of the old value |
| Changed scalar representation in exported storage | L0+L1 DWARF or L0+L2 headers for the variable-type finding |
| Changed tail rounding with stable field offsets | L0+L1 DWARF for the record-size finding in this fixture |
| Split RTTI identity, or excessive string capacity under the libstdc++ dual ABI | L0 finds the relevant export or dual-ABI change. The deployment verdict also needs the consumer's identity use or old allocation contract |
| Changed Itanium array cookie and user pointer | L0+L2 headers for the array-cookie finding. ELF and DWARF alone report no array-cookie diagnostic in this fixture |
| Failure to preserve RBX | L0. Compare the effect on the caller's RBX across both return paths. |
| Failure to restore RSP | L0. Compare the stack delta caused by `ret` and its optional immediate. |
| Changed MXCSR control bits | L0. Track stack saves, reloads and changes to the preserved control bits. |
| Changed x87 control word | L0. Track the saved control word and the value reloaded before return. |
| Direction flag set on return | L0. Track the final `std` or `cld` from the ABI's clear entry state. |

`abicheck compare --depth binary` reports `sysv_return_state_violated` for
these five classes. Each test uses same-sized, stripped ELF exports and a
native caller that checks the ABI property. A third build changes code and
restores the state, so the checker must accept it. The decoder admits short
straight-line bodies for uniquely named unversioned strong exports. Calls,
jumps, unknown opcodes, untracked memory and incomplete evidence leave the
return state unknown. The minimum is L0 for every supported pair. Additional
operations within a slot can still require new fixtures.

## Reproduce

```sh
python -m abiforge.run.sysv_boundary_audit > /tmp/sysv-boundary-evidence.csv
diff -u research/standard-space/sysv-boundary-evidence.csv /tmp/sysv-boundary-evidence.csv
python -m abiforge.run.sysv_boundary_audit --lean > /tmp/SysvBoundaryChecks.lean
python -m abiforge.run.sysv_boundary_audit --l2-blockers > /tmp/sysv-l2-blockers.json
(cd formal/lean && lake build && lake env lean /tmp/SysvBoundaryChecks.lean)
python -m pytest -q tests/test_sysv_boundary_witnesses.py
```

The [P0 rule crosswalk](sysv-boundary-rules.csv) places all 40 local
specification obligations under the same boundary operations and links
each to a representative. Its representatives illustrate the precise
effect named in the last column. The Lean export checks that the 12 initial
interaction edges name distinct pairs of local rules and each has a
composed campaign in the native registry. The remaining certification
work is proving representation invariance for each finite campaign and
establishing the native-to-model refinement for its concrete steps.

Formal CI checks the crosswalk and the generated table. The Linux ABI map
runs the new witnesses against binaries and headers built for the test.
