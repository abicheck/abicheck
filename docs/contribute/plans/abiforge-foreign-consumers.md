---
doc_type: contributor
audience: [contributor]
level: expert
lifecycle: active
generated: false
---

# ABIForge work plan for foreign consumers of C interfaces

**Status** — Proposed experiments and agent assignments. The first target
is Linux x86-64, ELF, glibc and SysV AMD64 LP64. Record other targets
separately. [ADR-034](../adr/034-managed-runtime-and-non-c-abi-frontends.md)
governs the boundary with language-specific frontends.

## Which contract crosses the boundary?

An extension can import a CPython symbol, call a bundled C library and
publish a capsule in the same process. Track each dependency separately.
The same extension can satisfy the first contract and break the second.

| Consumer → provider | What stays fixed | Independent observation |
|---|---|---|
| Wheel member → CPython | Candidate wheel and declared interpreter floor | Membership in the versioned Stable ABI, separately from actual import and call |
| Compiled extension → native dependency | Extension binary and interpreter | Resolved provider, imported symbol and returned payload after replacing the dependency |
| Python binding → C library | Original declarations and binding runtime | Lookup, layout and values under the original binding |
| Downstream extension → capsule or table | Downstream binary and expected descriptor | Lookup key, signature, version and availability of the required entry |
| Foreign object → C library | Original compiled consumer | Imported symbol, native layout and call observations |
| C object → foreign library | Original C client | Agreement of exported ABI with the producer's C declaration |

Count distinct operations and distinct consumer profiles separately. A
successful Rust provider run with a C client covers only the last direction.
Python source compatibility, native Rust layout and Go package compatibility
remain outside this inventory.

## Shared experiment contract

For each agent, deliver a finite expected matrix, a fixture generator,
an independent observation, an adapter score and tests for malformed
receipts. Reuse the native mechanism identifier for the same operation.
Keep bridge metadata in the experiment receipt. Record at least the
following information alongside the shared ABIForge result.

- Identify the consumer and provider by artifact digest, direction, full
  package member path, selected symbol or table entry, target and runtime.
  Include the compiler, flags, header or binding declaration digest,
  binding generator version and calling convention when applicable.
- Freeze the old consumer. For replacement experiments run old/old,
  new/new and old/new in separate processes. Verify the loaded provider
  with a release marker before checking the payload. Record compilation
  of the old source against the new header separately. Candidate-only
  audits have no old side.
- Save expected and observed values, units, stage of refusal, exact
  diagnostic and tool exit independently of the checker. A failed control,
  missing runtime, timeout or wrong loaded provider leaves the case open.
  Never use an invalid call, out-of-bounds read or crash as expected truth.
- Score through `abiforge/checkers/` after recording the oracle. Require
  the expected member, entity and detail at a stated evidence level.
  Record insufficient evidence separately from a measured miss. Changing
  the checker answer must leave the oracle receipt unchanged.

## Agent assignments

### F1. Distinguish Stable ABI membership from runtime success

Start independently with `abiforge/run/abi3_wheels.py`,
`abiforge/checkers/abicheck_cli.py::audit_wheel` and
`tests/test_abiforge_abi3_wheels.py`. The existing campaign builds wheels
with two members named `_core` in different packages and checks import,
call and per-member findings. Preserve the candidate-only semantics of
`abicheck/workflows/abi3_audit.py`.

1. Index the current `summary.json`, import logs and audit report by full
   member path. Derive expected symbol eligibility independently from a
   pinned CPython Stable ABI manifest and the declared floor. Keep
   `Py_LIMITED_API`, extension suffix and wheel tags as separate inputs.
2. Replay the same limited-API wheel below and at the introduction of
   `PyType_GetName`, then on the build interpreter. Retain a valid
   `PyLong_FromLong` control. A later interpreter can load a wheel that
   violates its declared minimum. The ordinary extension that uses
   `PyUnicode_AsUTF8` can import successfully while failing a requested
   Stable ABI audit.
3. Reject a receipt with the member names swapped, one member missing,
   a similarly named missing symbol or an unrelated import error.
   Accept when both the eligibility and runtime outcomes are reproduced,
   including the deliberate disagreement. Keep free-threaded runtimes
   outside this initial profile.

### F2. Replace a native dependency under a frozen Python extension

Start in parallel with F1. Own a new fixture under `abiforge/run/` and
its tests. Reuse the dependency controls in `c_abi_l2.py`. Build one
extension against a C library and hold its CPython imports constant.

- Remove a required import, then preserve the import and swap two
  equal-width fields in a record. For the latter use a provider-owned
  byte buffer with known length and distinct tagged values. Have the
  frozen client read the original offset within bounds. Compare the
  result with an independently compiled C client.
- Include an unchanged export and a private implementation edit as
  preserving controls. Deliberately load the old provider in a negative
  harness test. Distinguish loader failure from successful import with
  a wrong payload.
- Accept when the native comparison names the dependency and changed
  entity or explicitly records a gap, and the unchanged CPython audit
  earns no credit for detecting that native break.

### F3. Compare ctypes and CFFI with the native control

Reuse F2's provider pairs and expected payloads. Own only binding scripts,
their runner and tests. Pin Python, libffi and CFFI versions. Freeze
explicit `ctypes` argument and result types and a CFFI ABI-mode `cdef`.
For CFFI API mode compile the wrapper once and retain it across replacement.

Compare each binding's `sizeof`, alignment and field offsets against probes
compiled from each provider header. Exercise a removed symbol and the
same-size offset swap. Include an intentionally stale declaration with
an unchanged library. Attribute that disagreement to the binding. Check
prototype drift through declarations or lowering before attempting any
call with incompatible argument transport.

Accept when the three modes distinguish binding drift, dependency drift
and the unchanged control. Report unsupported forms separately. Keep
callback lifetime, ownership, varargs and error protocols for distinct
experiments with explicit safety and state invariants.

### F4. Reverse the existing Rust, Fortran and Go bridges

Inventory the `dependency_boundary` families in
`abiforge/model/c_abi_l2_inventory.py` and use
`abiforge/run/c_abi_l2_receipts.py` for the existing producer direction.
Start independently by indexing those receipts. Then reuse F2's C
providers for separate frozen Rust `extern "C"` with `repr(C)`, Fortran
`BIND(C)` with `ISO_C_BINDING`, and Go cgo consumers. Verify that the
chosen builds dynamically resolve the intended library. Keep generated
wrappers and headers with the receipt.

Require a removed import, unchanged opaque handle and tagged read in each
supported direction. A stale generated header must be distinguishable from
a changed provider. Keep Fortran descriptors and C++ exceptions crossing
a wrapper out of the ordinary record model. Accept when the report lists
every planned producer/consumer direction including unavailable toolchains.

### F5. Challenge the native model with runtime tables

After F1, keep ELF imports stable while changing one capsule key, descriptor
or table version. Use a frozen consumer that checks the descriptor before
calling. Include an unchanged descriptor and an appended unused entry as
controls under an explicit prefix-compatible table contract.

Require evidence of a runtime refusal or safe successful lookup. Preserve
unknowns when static extraction cannot see the table. Route product work
to [Cython](g25-cython-api-abi-frontend.md),
[NumPy](g26-numpy-capi-envelope.md) or
[binding runtimes](g44-binding-abi-provider.md). Wheel deployment has
[its own plan](g27-wheel-deployment-verification.md).

## Reduction and release criteria

For each proposed cross-language reuse, show which operation and inputs
are equal. For example, an affine offset proof can apply to F2 and F3
only after establishing the same base convention, stride, field offset
and legal index range. It says nothing about CPython symbol availability,
wrapper marshalling or the checker's ability to recover those facts.

Run the full bounded reference and the proposed representatives independently.
Compare the operation results, exact attributed findings, missing evidence
and detection of every seeded fault. A lost distinction splits the class.
Keep the full experiment when transfer to the checker remains unproved.
Publish per-direction coverage, unresolved cases and costs of builds,
imports, calls and comparisons separately. No branch may change public
checker policy or suppress existing regression jobs through these counts.
