/- SPDX-License-Identifier: Apache-2.0 -/
import PhaseTotal
import AbiLean.PhaseChoices
import AbiLean.PhaseLimits
import Lean

/-! Check transitive dependencies of every theorem in the initialization,
scheduling and capture modules, including private and auxiliary proofs. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.PhaseCPU, `AbiLean.PhaseCache, `AbiLean.PhaseCapture,
    `AbiLean.PhaseCertificate, `AbiLean.PhaseCheck, `AbiLean.PhaseChoices,
    `AbiLean.PhaseData, `AbiLean.PhaseDelta, `AbiLean.PhaseExists,
    `AbiLean.PhaseFiles, `AbiLean.PhaseFrame, `AbiLean.PhaseLast,
    `AbiLean.PhaseLimits, `AbiLean.PhaseLoop, `AbiLean.PhaseMachine,
    `AbiLean.PhaseProof, `AbiLean.PhaseRefinement, `AbiLean.PhaseSchedule,
    `AbiLean.PhaseScope, `AbiLean.PhaseStop, `AbiLean.PhaseTagRows,
    `AbiLean.PhaseTags, `AbiLean.PhaseWire, `PhaseGuard, `PhaseRealized,
    `PhaseMinimum, `PhaseTotal]
  let mut modules := 0
  let mut roots := #[]
  for idx in [:env.header.moduleNames.size] do
    let name := env.header.moduleNames[idx]!
    if names.contains name then
      modules := modules + 1
      for c in env.header.moduleData[idx]!.constants do
        if let .thmInfo t := c then
          roots := roots.push t.name
  let check : CollectAxioms.M Unit := roots.forM CollectAxioms.collect
  let (_, s) := (check.run env).run {}
  IO.println s!"Audited modules: {modules}"
  IO.println s!"Theorem declarations including auxiliaries: {roots.size}"
  IO.println s!"Axioms in the union of dependencies: {s.axioms}"
  unless modules == names.length && !roots.isEmpty do
    throwError "Modules or theorems missing"
  for a in s.axioms do
    unless [`propext, `Classical.choice, `Quot.sound].contains a do
      throwError "Unexpected axiom: {a}"

#print axioms AbiLean.PhaseTags.within
#print axioms AbiLean.PhaseTags.adjusted_refresh
#print axioms AbiLean.PhaseTags.restored
#print axioms AbiLean.PhaseLast.last_iff
#print axioms AbiLean.PhaseLast.diagnosed
#print axioms AbiLean.PhaseLast.counterexample
#print axioms AbiLean.PhaseLast.Exposes.changed
#print axioms AbiLean.PhaseLoop.drive_iff
#print axioms AbiLean.PhaseLoop.Run.finite
#print axioms AbiLean.PhaseData.refresh_eq
#print axioms AbiLean.PhaseFrame.Safe.operand
#print axioms AbiLean.PhaseCache.prepare_eq
#print axioms AbiLean.PhaseSchedule.exact_iff
#print axioms AbiLean.PhaseSchedule.safe
#print axioms AbiLean.PhaseSchedule.run_iff
#print axioms AbiLean.PhaseMachine.finite
#print axioms AbiLean.PhaseMachine.drive_iff
#print axioms AbiLean.PhaseFiles.guard_iff
#print axioms AbiLean.PhaseFiles.parse_iff
#print axioms AbiLean.PhaseScope.domain_iff
#print axioms AbiLean.PhaseCPU.single
#print axioms AbiLean.PhaseCPU.dual
#print axioms AbiLean.PhaseStop.single
#print axioms AbiLean.PhaseStop.dual
#print axioms AbiLean.PhaseStop.finite
#print axioms AbiLean.PhaseCertificate.projection
#print axioms AbiLean.PhaseCertificate.coverage
#print axioms AbiLean.PhaseCertificate.invariant
#print axioms AbiLean.PhaseCertificate.pair_loss
#print axioms AbiLean.PhaseCertificate.exit_loss
#print axioms AbiLean.PhaseDelta.separated
#print axioms AbiLean.PhaseDelta.point
#print axioms AbiLean.PhaseDelta.invariant
#print axioms AbiLean.PhaseCapture.check_iff
#print axioms AbiLean.PhaseCapture.segment
#print axioms AbiLean.PhaseCapture.no_extra
#print axioms AbiLean.PhaseWire.decode_iff
#print axioms AbiLean.PhaseWire.unique
#print axioms AbiLean.PhaseProof.verify_iff
#print axioms AbiLean.PhaseProof.unique
#print axioms AbiLean.PhaseLimits.replay
#print axioms AbiLean.PhaseLimits.orders_iff
#print axioms AbiLean.PhaseLimits.no_recovery
#print axioms AbiLean.PhaseGuard.accepted
#print axioms AbiLean.PhaseRealized.all_runs
#print axioms AbiLean.PhaseRealized.adjacent
#print axioms AbiLean.PhaseRealized.no_detector
#print axioms AbiLean.PhaseMinimum.all_pairs
#print axioms AbiLean.PhaseMinimum.necessary
#print axioms AbiLean.PhaseMinimum.exit_necessary
#print axioms AbiLean.PhaseRefinement.erase_iff
#print axioms AbiLean.PhaseRefinement.inspect_iff
#print axioms AbiLean.PhaseChoices.total
#print axioms AbiLean.PhaseChoices.alternative_traces
#print axioms AbiLean.PhaseChoices.loss_of_guarantee
#print axioms AbiLean.PhaseChoices.loss_of_possibility
#print axioms AbiLean.PhaseExists.stream
#print axioms AbiLean.PhaseExists.verified
#print axioms AbiLean.PhaseTotal.returns_iff
#print axioms AbiLean.PhaseTotal.all_pairs
