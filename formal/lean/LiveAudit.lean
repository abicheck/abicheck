/- SPDX-License-Identifier: Apache-2.0 -/
import LiveRealized
import LiveMinimum
import AbiLean.LiveTrace
import Lean

/-! Check every theorem in the live metadata modules, including private
lemmas and generated auxiliary proofs. Audit their dependencies too. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.LiveCertificate, `AbiLean.LiveConflict, `AbiLean.LiveDrive,
    `AbiLean.LiveExact, `AbiLean.LiveExecution, `AbiLean.LiveInstall,
    `AbiLean.LiveLayout, `AbiLean.LiveLoop, `AbiLean.LiveMap,
    `AbiLean.LivePlan, `AbiLean.LiveRead, `AbiLean.LiveSlices,
    `AbiLean.LiveSpace, `AbiLean.LiveTags, `AbiLean.LiveTrace,
    `LiveGuard, `LiveBoundary, `LiveRealized,
    `LiveMinimum]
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

#print axioms AbiLean.LiveMap.single_maps
#print axioms AbiLean.LiveMap.dual_maps
#print axioms AbiLean.LiveTags.restored
#print axioms AbiLean.LiveSlices.client_exact
#print axioms AbiLean.LiveSlices.reader_exact
#print axioms AbiLean.LiveSlices.owner_exact
#print axioms AbiLean.LiveSpace.apart_iff
#print axioms AbiLean.LiveLoop.stable_iff
#print axioms AbiLean.LiveLoop.Run.finite
#print axioms AbiLean.LiveConflict.failure_iff
#print axioms AbiLean.LiveConflict.counterexample
#print axioms AbiLean.LiveLayout.same
#print axioms AbiLean.LiveRead.readHost
#print axioms AbiLean.LiveRead.readProvider
#print axioms AbiLean.LivePlan.relative_ok
#print axioms AbiLean.LivePlan.single_eq
#print axioms AbiLean.LivePlan.dual_eq
#print axioms AbiLean.LiveInstall.realizes
#print axioms AbiLean.LiveExact.single_fetches
#print axioms AbiLean.LiveExact.dual_fetches
#print axioms AbiLean.LiveExact.single_guard
#print axioms AbiLean.LiveExact.dual_guard
#print axioms AbiLean.LiveExact.single_iff
#print axioms AbiLean.LiveExact.dual_iff
#print axioms AbiLean.LiveExecution.single_exact
#print axioms AbiLean.LiveExecution.dual_exact
#print axioms AbiLean.LiveDrive.drive_iff
#print axioms AbiLean.LiveDrive.single_eq
#print axioms AbiLean.LiveDrive.dual_eq
#print axioms AbiLean.LiveCertificate.raw_iff
#print axioms AbiLean.LiveCertificate.projection
#print axioms AbiLean.LiveCertificate.rows
#print axioms AbiLean.LiveCertificate.invariant
#print axioms AbiLean.LiveCertificate.coverage
#print axioms AbiLean.LiveCertificate.pair_loss
#print axioms AbiLean.LiveCertificate.exit_loss
#print axioms AbiLean.LiveTrace.projection
#print axioms AbiLean.LiveTrace.coverage
#print axioms AbiLean.LiveBoundary.adjacent
#print axioms AbiLean.LiveBoundary.facts
#print axioms AbiLean.LiveGuard.accepted
#print axioms AbiLean.LiveRealized.all_runs
#print axioms AbiLean.LiveRealized.no_detector
#print axioms AbiLean.LiveRealized.adjacent
#print axioms AbiLean.LiveMinimum.all_pairs
#print axioms AbiLean.LiveMinimum.necessary
#print axioms AbiLean.LiveMinimum.exit_necessary
