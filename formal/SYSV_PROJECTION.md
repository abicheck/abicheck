# What makes the projection complete?

A change breaks a client when the old release satisfies its contract and the
replacement fails it. Fix the client, environment, inputs and allowed observations
first. The observation might be successful compilation, the value of a named
field or an allowed set of traces. The Linux x86-64 SysV LP64 calling convention
by itself supplies no promise that a returned business value stays constant.

## A criterion independent of the catalog

In [SysvProjection](lean/AbiLean/SysvProjection.lean), `factors_iff` gives an
exact criterion for an arbitrary proposed projection π and contract P.

```text
(∃ judge, ∀ r, P(r) ↔ judge(π(r)))  ↔  (∀ r s, π(r) = π(s) → (P(r) ↔ P(s)))
```

The domain may consist of complete old/client/new configurations. A pair in
the same fiber with opposite verdicts rules out every exact judge over that
projection. The existential judge is a logical predicate. Executability and
a finite decision procedure need additional proofs. For finding every failure
alone the one-way implication from a real failure to a witness suffices.

`Limits.one_label` shows why counting tags cannot establish coverage. An
unrestricted reply could encode the entire semantics under any chosen tag.
A meaningful projection fixes the observations independently and constrains
what a provider sees and may return.

## From raw paths to contacts

`Machine.step` and `Machine.stop` have no slot labels. For each release,
initialize `Simulation.rel` with the same frozen consumer and empty history.
At **every** related state, prove all three local obligations.

1. A terminal observation agrees with the consumer's result.
2. A hidden edge preserves the relation with unchanged consumer and history.
3. A visible edge issues the consumer's request, returns the provider's answer
   for this history and continues in related states.

`no_omission` lifts a contract regression on two terminating paths to two
concrete edges after the same visible prefix, with the same request and
different replies. The slot is among the 30 entries in
[SysvBoundary](lean/AbiLean/SysvBoundary.lean) and belongs to one of seven
operations. The proof compares visible steps and allows different numbers of
hidden steps. A first differing reply alone need not cause a regression.

`Limits.silent_loop` satisfies the simulation even though it loops forever.
`Progress` demands a result or a successor at every related state and a
decreasing rank for hidden edges. Together with the inductive consumer,
`total_result` gives termination and a unique observable result on all branches.
For genuine nondeterminism use a specified schedule or a refinement of sets
of allowed traces. Divergence, fairness and blocking need explicit semantics.
`same_result_of_representatives` transfers a finite comparison only when a
partition covers every request with its history and preserves both providers.

## A checked instance

[SysvAccessProjection](lean/AbiLean/SysvAccessProjection.lean) specifies unsigned
little-endian 32-bit reads in a stable buffer pointed to by RDI, with a valid
return and the result in EAX. The grammar is `8b 07 c3` or `8b 47 dd c3` with
`dd < 128`. `execution_iff` relates all terminating paths of this grammar to the
byte checker. `certified` discharges simulation and progress. An unsupported
instruction or truncated read yields no certificate. `finite_tests` proves that
offsets 0 through 127 suffice for comparing all such reads **in bounds on both
sides**. It does not classify a new out-of-bounds read.

In `frozen_regression` the old client sees a different value on the new
object and the rebuilt reader restores the promised value. The two displacements
must differ. Given their bit offsets as evidence for the same field, the
modeled raw `fires` rule holds. This claim excludes extraction, opacity policy
and the final analyzer verdict. `size_insufficient` rules out a simulation
using only the old displacement and record size when equal sizes hide a
changed result.

[SourceProjection](lean/AbiLean/SourceProjection.lean) starts from elaborated
lexical bindings, public aggregates and initialized integers. It covers arbitrary
finite lists of direct reads and arbitrary finite field depth. `break_iff_witness`
identifies a missing name, non-record intermediate value, missing member,
non-integer leaf or changed integer. `rejects_iff_witness` separates failed
rebuilds from `differs_iff_witness` for successful rebuilds with changed values.
`unordered_declarations_insufficient` exhibits a collision under permutation.
`no_uniform_suite` extends both environments to agree with every test in an
arbitrary finite suite while differing on a newly chosen name.

[CompatibilityProjection](lean/AbiLean/CompatibilityProjection.lean) checks two
independent clients of one release. `break_iff_evidence` proves necessity and
sufficiency of one of six diagnoses for this joint contract. It requires the
three terminating reads (old, replaced, rebuilt), the restored result and a
previously valid list of source expressions. There is no minimality claim.
The six diagnoses and the 30 generic slots have different scopes.

## Replay

With Lean 4.15.0 and, for the native step, Linux x86-64, GCC/G++, Python
and pyelftools, run from the repository root.

```sh
python -m formal.experiments.projection_replay --json /tmp/projection.json --lean /tmp/ProjectionReplay.lean
diff -u formal/lean/AbiLean/ProjectionReplay.lean /tmp/ProjectionReplay.lean
cd formal/lean
lake build AbiLean.ProjectionReplay
```

The [generator](experiments/projection_replay.py) reads function bytes from
linked ELF files, runs old and rebuilt clients against three DSOs, and compiles
eight variants of a fixed source client with global and block-scope headers,
in C17 and C++17. Copying bytes into a client-owned object avoids type punning
across versions. The binary contract is that the tag stays 7. Both objects
occupy eight bytes. Swapping the two words changes the old read to 11 while
the rebuilt read remains 7. Changing only the other word preserves the old read.

The GCC workflow compares the generated Lean file with
[ProjectionReplay](lean/AbiLean/ProjectionReplay.lean), which the normal
Lean build checks. A compiler producing different instructions triggers review.
Source rejection requires an error at the expression. The replay compares
outcomes, without proving diagnostic text corresponds to a particular rule.

## From projection to deployed ELF files

The [two-call relay profile](RELAY_GRAPH.md) discharges a separate
byte-to-observation obligation for a restricted dynamic deployment.
`RelayFiles.domain_iff` connects a semantic input predicate to the inspector.
`physical_inspection` connects the result to a loader refusal or a placed
instruction run. The [local theorem](lean/AbiLean/RelayLocal.lean)
then characterizes the loss of an old pair. The projection criterion
above still needs a proof for each newly admitted instruction, loader
policy or source construct. The [coverage map](VERIFICATION_COVERAGE.md)
tracks these obligations across the models.

## Remaining trust boundary

[The static ELF proof](ELF_PROJECTION.md) checks the mapping and call for a
separate single-segment profile. The DSO experiment above uses dynamic loading.

The compiler and platform observations are empirical. The association
of source names with the environments, the meaning of the two opcodes,
pyelftools extraction, linker, loader and execution platform are trusted.
There is no universal translation proof for arbitrary C or C++ here.

An extension needs independent language and machine semantics, a checked
translation or per-artifact certificate, a domain predicate and proofs of
initialization, step coverage, observations and progress or divergence for the
new cases. Pin compiler options, preprocessing, standard dialect, ABI extensions,
environment and behavior allowed by the contract. Treat any unhandled
construct as outside the claim. Search for pairs with equal projections and
different contract outcomes before extending the catalog. Tests can find a
counterexample, while coverage requires discharge of the universal obligations.
