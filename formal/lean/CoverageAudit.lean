/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageMaximum
import AbiLean.CoverageEvidence
import AbiLean.CoverageLimit
import Lean

/-! Check the transitive dependencies of every theorem in this stage. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.CoverageBinary,
    `AbiLean.CoverageBranching,
    `AbiLean.CoverageContract,
    `AbiLean.CoverageEvidence,
    `AbiLean.CoverageFrontier,
    `AbiLean.CoverageLimit,
    `AbiLean.CoverageMaximum,
    `AbiLean.CoverageSource,
    `AbiLean.CoverageTimed,
    `AbiLean.CoverageTransfer]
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

#print axioms AbiLean.CoverageContract.loss_iff
#print axioms AbiLean.CoverageContract.local_iff
#print axioms AbiLean.CoverageContract.uniform_iff
#print axioms AbiLean.CoverageContract.Boundary.necessary
#print axioms AbiLean.CoverageContract.Boundary.not_closed
#print axioms AbiLean.CoverageContract.Boundary.no_uniform
#print axioms AbiLean.CoverageBranching.complete
#print axioms AbiLean.CoverageTransfer.maximal
#print axioms AbiLean.CoverageTransfer.compose
#print axioms AbiLean.CoverageTransfer.transfer
#print axioms AbiLean.CoverageMaximum.maximal_iff
#print axioms AbiLean.CoverageMaximum.outside_iff
#print axioms AbiLean.CoverageMaximum.local_complete
#print axioms AbiLean.CoverageMaximum.timed
#print axioms AbiLean.CoverageMaximum.source
#print axioms AbiLean.CoverageTimed.binary
#print axioms AbiLean.CoverageTimed.adaptive
#print axioms AbiLean.CoverageSource.cfg_separates
#print axioms AbiLean.CoverageSource.source_loss
#print axioms AbiLean.CoverageSource.rebuilt_loss
#print axioms AbiLean.CoverageEvidence.optimal_iff
#print axioms AbiLean.CoverageEvidence.repair_iff
#print axioms AbiLean.CoverageEvidence.finite_eq
#print axioms AbiLean.CoverageEvidence.Timed.impossible
#print axioms AbiLean.CoverageEvidence.Timed.raw_iff
#print axioms AbiLean.CoverageLimit.testable_iff
#print axioms AbiLean.CoverageLimit.no_adaptive
#print axioms AbiLean.CoverageLimit.sharp
#print axioms AbiLean.CoverageLimit.finite_iff
