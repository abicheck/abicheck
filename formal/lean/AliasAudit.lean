/- SPDX-License-Identifier: Apache-2.0 -/
import AliasSharp
import Lean

/-! Collect the transitive dependencies of all declarations proved in
the shared-read modules, including generated auxiliary declarations. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.AliasAgreement, `AbiLean.AliasBasis, `AbiLean.AliasBytes,
    `AbiLean.AliasCPU, `AbiLean.AliasCertificate, `AbiLean.AliasContract,
    `AbiLean.AliasCount, `AbiLean.AliasEdit, `AbiLean.AliasEvents,
    `AbiLean.AliasExecution, `AbiLean.AliasExit, `AbiLean.AliasFiles,
    `AbiLean.AliasLink, `AbiLean.AliasModel, `AbiLean.AliasModes,
    `AbiLean.AliasPlacement, `AbiLean.AliasProbes, `AbiLean.AliasReach,
    `AbiLean.AliasTables, `AbiLean.AliasViews, `AliasWitness,
    `AliasEdges, `AliasRealized, `AliasSharp]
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

#print axioms AbiLean.AliasFiles.parseData_iff
#print axioms AbiLean.AliasFiles.parseBase_iff
#print axioms AbiLean.AliasLink.report
#print axioms AbiLean.AliasLink.binds_iff
#print axioms AbiLean.AliasPlacement.install_iff
#print axioms AbiLean.AliasPlacement.slots
#print axioms AbiLean.AliasPlacement.operand
#print axioms AbiLean.AliasPlacement.code
#print axioms AbiLean.AliasModel.domain_iff
#print axioms AbiLean.AliasModel.inspect_iff
#print axioms AbiLean.AliasExecution.all_orders
#print axioms AbiLean.AliasExecution.no_divergence
#print axioms AbiLean.AliasExecution.runs_iff
#print axioms AbiLean.AliasCertificate.projection
#print axioms AbiLean.AliasCertificate.coverage
#print axioms AbiLean.AliasCertificate.binding
#print axioms AbiLean.AliasCertificate.inclusion_loss
#print axioms AbiLean.AliasCertificate.equivalence
#print axioms AbiLean.AliasCertificate.pair_loss
#print axioms AbiLean.AliasCertificate.exit_loss
#print axioms AbiLean.AliasCertificate.all_statuses
#print axioms AbiLean.AliasCertificate.cancellation_iff
#print axioms AbiLean.AliasContract.loss
#print axioms AbiLean.AliasContract.unique
#print axioms AbiLean.AliasExit.loss
#print axioms AbiLean.AliasExit.unique
#print axioms AbiLean.AliasExit.hidden_iff
#print axioms AbiLean.AliasBytes.joint_iff
#print axioms AbiLean.AliasCount.mem_iff
#print axioms AbiLean.AliasCount.equal_limit
#print axioms AbiLean.AliasEdit.replace
#print axioms AbiLean.AliasReach.mandatory
#print axioms AbiLean.AliasReach.reachable_iff
#print axioms AbiLean.AliasReach.exact_count
#print axioms AbiLean.AliasModes.exact_minimum
#print axioms AbiLean.AliasModes.same_iff
#print axioms AbiLean.AliasProbes.reconstruct
#print axioms AbiLean.AliasProbes.preservation
#print axioms AbiLean.AliasProbes.two
#print axioms AbiLean.AliasViews.code_iff
#print axioms AbiLean.AliasWitness.checked
#print axioms AbiLean.AliasWitness.correlation
#print axioms AbiLean.AliasWitness.shared_change
#print axioms AbiLean.AliasWitness.masked_first
#print axioms AbiLean.AliasWitness.hidden_fault
#print axioms AbiLean.AliasWitness.strict
#print axioms AbiLean.AliasWitness.blind
#print axioms AbiLean.AliasWitness.probe_minimum
#print axioms AbiLean.AliasWitness.sharp
#print axioms AbiLean.AliasWitness.minimum
#print axioms AbiLean.AliasWitness.necessary
#print axioms AbiLean.AliasWitness.exit_necessary
#print axioms AbiLean.AliasEdges.checked
