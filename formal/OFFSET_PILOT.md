# Independent checks for ABI findings

The first experiment covers `TYPE_FIELD_OFFSET_CHANGED` on plain C records.
The checker, its default release policy and the JSON schema stay unchanged.
The pilot is opt-in. Its certificate checker imports only the Python standard library.

## Reproduce

Use a checkout with the project installed in editable mode. Put its
`abicheck`, CastXML, Bash and GCC on PATH on Linux x86-64. Use a fresh output
directory. The generation step compiles and runs the repository's trusted C fixtures.

```sh
python -m abiforge.run.offset_pilot /tmp/rec-evidence
python -m abiforge.run.offset_pilot /tmp/rec-evidence --replay
pytest -o addopts='' -q tests/test_offset_certificate.py tests/test_lean_field_offset_rule.py
```

Replay takes the saved files and the checkout's reference table and opaque
headers. It runs neither the binaries nor the detector. It recomputes the checks,
then compares the whole receipt including the input digests. Keep the original
receipt in trusted storage. Checksums detect drift against that copy. Anyone
who can replace the evidence and receipt together can fabricate observations.
Use a fresh run for a new compiler or checkout. Logs and binaries may contain local paths.

## Contract and evidence

The source is [the fixture](fixtures/run_experiment.sh). The pilot copies it
into each case and generates both exposed headers. It requires 8-bit bytes,
32-bit int, a library-owned allocation and a fixed pair of callable declarations.
Insert x once, preserve the names, types and relative order of a and b, and
preserve the accessor. A separate compilation measures offsetof in bits and
asserts record size. Each old client is linked once and run with each library.
The opaque library always performs its own private middle insertion. Repeating
it checks isolation across runs and counts as one distinct control.

| New order | Old reader a | Old reader b | Exact moved fields in bits | Overall default |
|---|---|---|---|---|
| x a b | 1 → 7 | 42 → 1 | a 0 → 32, b 32 → 64 | BREAKING |
| a x b | 1 → 1 | 42 → 7 | b 32 → 64 | BREAKING |
| a b x | 1 → 1 | 42 → 42 | none | COMPATIBLE |

Both accessor clients must read 42 throughout. The append outcome depends on
this pointer API and provider allocation. Arrays, embedding and allocation by
the old caller require separate tests. A public offset claim for the opaque
record fails the run. The pilot checks its forward declarations and accessor,
without claiming to measure private field offsets.

| Boundary | Existing asset | Pilot check | Remaining trust |
|---|---|---|---|
| Edit → source | [E10](FRAGMENT.md), [E16](RECORD_EDIT_FRAGMENT.md) | Exhaust three slots, exact generated declarations, unchanged member types | Model of ordinary int records |
| Source → layout | [layout probes](../abiforge/run/layout_probe.py) | Compare declared offsets with a compiled probe including rec.c | Same flags, compiler and source as the linked library |
| Layout → old read | [fixture clients](fixtures/consumers/) | Predict both reads from the contents at their old slots and check controls | ABI experiment on these binaries, no portable C semantics claim |
| Evidence → claim | [Lean rule](lean/AbiLean/FieldOffset.lean), [D2](../abiforge/run/detector_transfer.py) | Compare every offset row, owner, field, direction and multiplicity against evidence and the exported fires table | The table is a checked-in output. Python conformance is tested |
| Claim → policy | [adapter](../abiforge/checkers/offset_certificate.py) | Require in-contract, breaking severity and decision, then separately test CLI verdict and exit | Default policy for this fixture only |
| Run → replay | [existing decision replay](../abicheck/contract_replay.py) | [Pilot](../abiforge/run/offset_pilot.py) rechecks saved observations independently of original decisions | Trusted inputs and original receipt |

[verify_offsets](../abicheck/policy/offset_verifier.py) accepts declared and
measured field maps for each side in canonical name order, plus typed claims.
The v1 rule assumes stable field names and disjoint ordinary members. The
caller owns widths, identity and exposure. Duplicate names or starts, negative
or non-byte offsets, wrong units, source conflicts and malformed claims fail.
Missing offsets, mismatched targets or uncertain exposure yield unknown.
An empty matched projection can establish unchanged starts only when shared
fields exist. The driver accepts only the expected outcome per case.

`AbiLean.emitsBreaking_sound` proves existence of an admissible client and
valuation under sound evidence and unique names. The client need not fail
on every call. The experiment uses its bounded truth table and measures concrete
clients. It does not verify extraction, the compiler, all Python paths or absence
of other ABI changes. No finding changes a release gate through this experiment.

## Rollout plan

Borrow the separation of [specifications and assumptions](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md),
[independent rechecking](https://github.com/anthropics/rattle/tree/main/rattle/bootstrap/recheck)
and [backend refinement](https://github.com/anthropics/rattle/tree/main/rattle/compiler/backend/refinement).
Keep Lean as the model and keep compiler observations separate. Each step below
has a deliverable and a condition for advancing. See [assurance](ASSURANCE.md) for the implemented subsets and remaining limits.

| Step | Work and owners | Acceptance and fallback |
|---|---|---|
| 0. Offset pilot | abiforge run and checker adapter, abicheck policy verifier, integration and mutation tests | Three exact projections, four clients per pair, opaque control, offline recheck. Reject mismatches without changing user reports |
| 1. Generalize operators | Extend abiforge model/exact.py, operators/layout.py and run/cells.py with requires, changes, preserves and allowed side effects. Reuse the existing operator registry and coverage ledger. Emit separate generated, built, measured, checked, unsupported and invalid counts | Replay insertions from E10 and swaps, removals and retypes from E16. Every cell has one terminal state. A wrong edit fails generation even if the checker verdict matches. Keep unsupported cells visible |
| 2. Bind evidence | In extract and model, carry per-side target, producer, artifact digest, matching key, units and exposure using fact_provenance and contract_evidence. Add a compare projection for matched members. Keep the verifier independent of detector code | Run header-only, DWARF-only and combined lanes with GCC and Clang. Inject missing, conflicting and stale facts. Unresolved identity and profile changes never count as verified. Track rejection reasons per lane |
| 3. Recheck at scale | Export Lean fixtures in CI from the pinned toolchain. Compare model outputs with the typed projection and existing exact assertions. Use E16's old consumers in both directions where safe | Zero unexplained mismatches within the declared fragment, including controls. Count all skipped cells. Rebuild Lean exports and check for drift. Retain full runs until transfer is justified |
| 4. Extend the rule set | Start with enum values (E12), then parameter and return transport (E13–E15), and record size with explicit client allocation or array stride. Give each rule its own assumptions and counterexample | For each rule, require a Lean model or an explicit empirical label, a positive witness, a negative control and mutation tests for each premise. Do not infer a size break from an offset result |
| 5. Compose edits | Extend DetectorTransfer and CompatibilityBasis with precondition composition, order, masking and cancellation. Generate insert + packing, offset + signedness, size + stride pairs | Compare both orders and singles against exhaustive bounded pairs. Reduce a campaign only for a proved observation and fixed context. Retain the E4 counterexample as a regression |
| 6. Machine boundaries | Extend c_abi_l2_native and aggregate_transport using the [Rattle adapter](https://github.com/anthropics/rattle/blob/main/rattle/compiler/backend/abi/ffi/adapters/src/plan.rt). Compare pointer + length with a two-word struct after 4, 5 and 6 integer arguments. Cross with sret, callbacks and mixed SSE/INTEGER arguments | Compare compiler IR, frozen register observations and old clients. Keep target profiles distinct. Evaluate an executable x86 model on a small subset only if it adds independent observations |
| 7. Product integration | Workflows collect optional sidecars. Report owns schema/versioning. Policy keeps raw rule, exposure, impact and gate separate. Reuse contract_replay for historical decision vs reevaluation. Add evidence links and assumptions with confirmed, assumed and unknown states | Run in shadow mode first. Compare existing CLI, Python and Action outputs and exit codes. Reject unsupported evidence versions. Require a separate policy decision before any CI gate change. Disable sidecar production to roll back |
| 8. Contract research | Prototype an isolated spec relation for old callers. Check old preconditions imply new ones and old preconditions plus new postconditions imply old guarantees. Track termination, ownership, effects, callbacks, axiom changes and downstream proof rebuilds separately | Publish proved, refuted with witness, and unknown. Require a real interop artifact before adding a Rattle frontend. Never promote solver timeout to a break or a pass |

For steps 1–3, report coverage as counts by obligation and evidence lane.
Record the first failing transition and preserve raw inputs for replay.
Keep the ordinary fast unit suite free of external compilers. Run compiled
cases under the integration marker and large fragments on the existing
campaign schedule. No new default dependency on Rattle, AnTT or a solver.

## Full-space offset checks

[Run and replay E10 and E16](OFFSET_CAMPAIGN.md) to check the pilot rule over 15,620 edits. The standalone campaign covers the bounded offset portion of steps 1–3. [Edit contracts, provenance and replay CI](ASSURANCE.md) extend this experiment. They do not change the release gate.
