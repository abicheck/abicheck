# The largest domain with exact local explanations

A coverage claim needs a domain of programs, clients and deployment
conditions selected independently of the checker. It also needs a
contract. A source build, an already linked client and the outputs
of either executable can fail independently.

[CoverageMaximum.maximal_iff](lean/AbiLean/CoverageMaximum.lean) gives
a necessary and sufficient condition for **faithful translation and a
finite observation prefix explaining each lost behavior**. The result
is relative to a fixed semantics, extractor, model and policy. It does
not assign a probability or a size to the set of all programs.

## What the criterion tests

For a given input, consider each allowed extraction, both library
versions and each modeled observation channel. The criterion requires

1. At least one extraction exists.
2. Every possible real observation is in every corresponding model.
3. Every modeled observation is possible in the real semantics.
4. For every required trace, if the target can match every finite
   prefix, one of its runs also matches the entire trace.

The first three clauses ensure faithful translation. The fourth is
relative closure of the target behavior set at the requested traces.
These are semantic conditions, without a premise about a catalog
containing every failure. `greatest` proves that the set defined by
these conditions is itself certified. Every certified domain is a
subset of it. `outside_iff` describes exactly how membership can fail.
An out-of-scope input and a broken library are different diagnoses.

For a proposed domain, fix it *before* applying this test. Prove each
clause from the underlying file format, language or transition rules,
or give a counterexample. Restricting the domain to parser successes
would remove evidence of missed inputs. The maximum here concerns both
translation and finite explanations. A yes/no question alone may
need much less information.

## What can go wrong with a finite catalog?

[CoverageContract](lean/AbiLean/CoverageContract.lean) represents a
behavior as a maximal trace. A finite list of visible events can end
in return, refusal, or silent divergence. A productive infinite trace
has no last event. A system may allow many traces. The policy chooses
which channels to compare and in which directions. Preserving old
possibilities asks for old-set inclusion in the replacement. Forbidding
new outcomes reverses it. Requiring both gives equality. Preserving one
successful choice alone cannot rule out a newly possible hang.

For a particular required trace missing from the target, the first
unmatchable prefix has one of five forms. The target has no run at all,
or it first fails to match an event, a return, a refusal or a marker of
silent divergence. `Local.unique` proves uniqueness of depth and form
for that trace. If every finite prefix still matches, the sixth form
is a missing infinite limit. `loss_iff` proves exactness of the six
forms for trace inclusion. `Boundary.necessary` exhibits the need for
each form under that labeling. Other traces of the same program may
have different explanations.

These forms classify **observations**. They do not identify the ELF
record or source-language rule responsible. The proof of absence of
matching target traces can itself require unbounded reasoning. A silent
divergence marker records a semantic fact. A timeout cannot establish
that fact in general.

### Three different boundaries

| Question | Checked result |
| --- | --- |
| Does every missing trace have a finite distinguishing prefix? | [local_iff](lean/AbiLean/CoverageContract.lean) proves the exact closure criterion. Every finite demanded trace, including its terminal observation, has this property. |
| Does one depth work for all traces? | [uniform_iff](lean/AbiLean/CoverageFrontier.lean) characterizes a common bound. `Boundary.no_uniform` shows that pointwise finite witnesses can require unbounded depth. |
| Can a finite adaptive experiment decide agreement at every input? | [CoverageLimit.testable_iff](lean/AbiLean/CoverageLimit.lean) requires and suffices to have a finite distinguishing list for a baseline in the family with decidable answer equality. The theorem assumes total probes. |

For example, let the target allow precisely all runs that emit the
same event some finite number of times and then return. Every prefix
of an infinite stream of that event is possible. The stream itself is
absent. [Boundary.no_local](lean/AbiLean/CoverageFrontier.lean) proves
there is no finite distinguishing prefix. In the reverse direction,
each missing finite trace can be distinguished at its own return, with
no common depth.

[CoverageBranching.complete](lean/AbiLean/CoverageBranching.lean) proves
a positive result from an independent transition system. If, for a
given state and next visible event, the set of successors is finite
and *every* infinite path is admitted, matching prefixes of arbitrary
length yield a matching path. The state space itself may be infinite.
A fairness filter or an unbounded sequence of hidden steps between
visible events can invalidate those hypotheses. They require proof
for the projected machine.

Even when all probes terminate, an adaptive tester can miss an input.
[CoverageLimit](lean/AbiLean/CoverageLimit.lean) uses a total Boolean
program that differs from a constant at a single unqueried index.
Any tester stopping on the constant can see exactly the same answers
on a different function. On a restriction to n possible exceptional
positions the exact worst-case budget is n. With a finite answer
alphabet, one common finite suite separates every pair precisely when
there are only finitely many distinct behaviors. The same example
has a direct syntax-based decision procedure. The impossibility is
specific to black-box evidence. [ReturnLimits](lean/AbiLean/ReturnLimits.lean)
treats a different obstruction for an unbounded program language and
a precisely specified class of checkers.

## How to close a translation gap

[CoverageTransfer](lean/AbiLean/CoverageTransfer.lean) permits many
artifacts per input. `compose` transfers exactness through successive
relations, with the next proof required on every reached intermediate
artifact. `maximal` shows that some exact observation model exists just
when extraction covers the domain and any two worlds sharing evidence
have equal observation sets. This is mathematical existence. To run a
checker, implement the model and prove that it terminates on its scope.

[CoverageEvidence](lean/AbiLean/CoverageEvidence.lean) treats a fixed
loss predicate. For all worlds consistent with one measurement, a
definite loss requires all of them to fail. A definite pass requires
all to pass. A mixture forces an inconclusive answer. If no world is
consistent the evidence is unsupported. `optimal_iff` proves maximal
informativeness among sound answers and `finite_eq` implements the
rule for an exhaustively enumerated family with an exact per-world
test. `repair_iff` gives an acceptance criterion for a new field in
the measurement. It must distinguish every old ambiguous pair in
which one world loses the contract and the other keeps it.

## Which parts have concrete proofs?

| Independent input and observation | Instantiation and remaining boundary |
| --- | --- |
| Two fixed ELF readers and five provider files, serialized updates, old successful histories | [CoverageTimed.input_iff and translated](lean/AbiLean/CoverageTimed.lean) prove extraction coverage and both inclusions for the admitted grammar and relational execution. [CoverageBinary.binary](lean/AbiLean/CoverageBinary.lean) proves that ten cold checks of open availability suffice when numbers are hidden. [TimedSuite](lean/AbiLean/TimedSuite.lean) adds one write probe for exact values. `TimedTables.separates` checks actual ELF literals that preserve availability and change the returned value. See [the measured runs](TIMED.md). |
| Two headers, one source client and two matched executable/library pairs | [RecordAgreement.certified](lean/AbiLean/RecordAgreement.lean) carries all four axes through the byte checks. [RecordLink.cross](lean/AbiLean/RecordLink.lean) derives support and results for the mixed pair. [RecordPolicy.complete](lean/AbiLean/RecordPolicy.lean) covers the four local causes for the [two-word record profile](RECORD_REPLACEMENT.md). |
| Direct reads of a [DSO-owned versioned object](EXPORTED_OBJECT.md) | [ExportAgreement.accepted](lean/AbiLean/ExportAgreement.lean) covers both releases. [ExportBoundary.complete and maximum](lean/AbiLean/ExportBoundary.lean) prove local completeness and the exact information needed for a sound answer. [ExportWitness](lean/ExportWitness.lean) proves that two libraries alone can hide both a storage loss and a changed value. |
| Client and two header files as bytes | [HeaderContract.certified](lean/AbiLean/HeaderContract.lean) proves the direct-read translation through elaboration to observation tables. [HeaderSuite.complete](lean/AbiLean/HeaderSuite.lean) gives a finite family for each baseline. [HeaderUnseen.impossible](lean/AbiLean/HeaderUnseen.lean) rules out a universal fixed family. See the [grammar and trust boundary](HEADER_SOURCE.md). |
| Finite elaborated environments with ordered declarations and nested integer field uses | [CoverageSource.translation](lean/AbiLean/CoverageSource.lean) proves coverage and exactness of projection to two result vectors for old-valid inputs. Four mechanisms explain rejection. The fifth changes a value after a successful rebuild. `unseen` proves that any fixed finite collection of uses can miss such a change. This input starts after elaboration. |

The [direct-read experiment](experiments/coverage_cfg.py) builds an
unchanged client against eight headers with GCC and Clang, in C17 and
C++17. All four runs returned 7 for the original and for an unrelated
field change. Four headers per run were rejected. A changed integer
and a shadowing declaration each returned 8. The generated certificate
compares all 32 outcomes with the elaborated environments in Lean.
That experiment supplied its environments by hand. The [byte-level
replay](HEADER_SOURCE.md) includes all eight cases and derives the
environments from source in Lean. Compiler conformance, diagnostics and
native capture still require independent evidence.

The profiles activate only their own channels. A missing channel is
outside the advertised scope. No theorem here translates arbitrary
C or C++ text, links every system library, proves the actual glibc
transition system or establishes a complete causal catalog for all
Linux ABI changes. The [expansion plan](../docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64)
tracks those obligations separately.

## Reproduce

Use Lean 4.15.0 from the repository root.

```sh
bash formal/experiments/coverage_kernel.sh
python3 -B -m formal.experiments.proof_coverage --check
```

With GCC, G++, Clang and Clang++ on PATH, check the header examples
independently.

```sh
out=$(mktemp -d)
python3 -B -m formal.experiments.coverage_cfg --out "$out/cfg"
(cd formal/lean && lake env lean -j1 "$out/cfg/CoverageCfg.lean")
```

[CoverageAudit](lean/CoverageAudit.lean) traverses all theorem
dependencies in the ten general modules, including private and
auxiliary declarations. The audit rejects dependencies outside
`propext`, `Classical.choice` and `Quot.sound`. The [timed replay](TIMED.md#reproduce)
checks the generated ELF instance separately.
