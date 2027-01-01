/- SPDX-License-Identifier: Apache-2.0 -/
import OwnerRealized
import OwnerMinimum
import AbiLean.OwnerLocal
import Lean

/-! Collect the transitive dependencies of all declarations proved in
the two-provider modules, including generated auxiliary declarations. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.OwnerCPU, `AbiLean.OwnerCertificate, `AbiLean.OwnerDual,
    `AbiLean.OwnerFiles, `AbiLean.OwnerInstall, `AbiLean.OwnerJoint,
    `AbiLean.OwnerLink, `AbiLean.OwnerLocal, `AbiLean.OwnerLoss,
    `AbiLean.OwnerModel, `AbiLean.OwnerOrigin, `AbiLean.OwnerPath,
    `AbiLean.OwnerPlacement, `AbiLean.OwnerProbes, `AbiLean.OwnerSearch,
    `AbiLean.OwnerSingle, `AbiLean.OwnerSources, `OwnerWitness,
    `OwnerMinimum, `OwnerRealized]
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

#print axioms AbiLean.AliasLink.scope_inputs
#print axioms AbiLean.OwnerFiles.demand_iff
#print axioms AbiLean.OwnerFiles.offer_iff
#print axioms AbiLean.OwnerFiles.domain_iff
#print axioms AbiLean.OwnerPath.select_iff
#print axioms AbiLean.OwnerPath.representatives_iff
#print axioms AbiLean.OwnerPath.swap_iff
#print axioms AbiLean.OwnerSearch.inspect_iff
#print axioms AbiLean.OwnerSearch.possible_row_iff
#print axioms AbiLean.OwnerSearch.invariant_iff
#print axioms AbiLean.OwnerSearch.exchange
#print axioms AbiLean.OwnerLink.commit_eq
#print axioms AbiLean.OwnerLink.ready_iff
#print axioms AbiLean.OwnerLink.peer_iff
#print axioms AbiLean.OwnerLink.slot_iff
#print axioms AbiLean.OwnerPlacement.separated
#print axioms AbiLean.OwnerPlacement.code
#print axioms AbiLean.OwnerPlacement.selected
#print axioms AbiLean.OwnerPlacement.operand
#print axioms AbiLean.OwnerInstall.install_iff
#print axioms AbiLean.OwnerCPU.execute
#print axioms AbiLean.OwnerCPU.no_divergence
#print axioms AbiLean.OwnerCPU.observed_iff
#print axioms AbiLean.OwnerDual.dual_iff
#print axioms AbiLean.OwnerSingle.single_iff
#print axioms AbiLean.OwnerCertificate.projection
#print axioms AbiLean.OwnerCertificate.coverage
#print axioms AbiLean.OwnerCertificate.row_iff
#print axioms AbiLean.OwnerOrigin.sources
#print axioms AbiLean.OwnerOrigin.compatible
#print axioms AbiLean.OwnerOrigin.pair_bytes
#print axioms AbiLean.OwnerOrigin.Winners.address
#print axioms AbiLean.OwnerLocal.fields
#print axioms AbiLean.OwnerLoss.pair_loss
#print axioms AbiLean.OwnerLoss.exit_loss
#print axioms AbiLean.OwnerJoint.physical_iff
#print axioms AbiLean.OwnerJoint.physical_reads
#print axioms AbiLean.OwnerJoint.realized_iff
#print axioms AbiLean.OwnerJoint.exact_count
#print axioms AbiLean.OwnerProbes.reconstruct
#print axioms AbiLean.OwnerProbes.recover
#print axioms AbiLean.OwnerProbes.rows_iff
#print axioms AbiLean.OwnerProbes.event_rows_iff
#print axioms AbiLean.OwnerProbes.exact_minimum
#print axioms AbiLean.OwnerMinimum.embedding
#print axioms AbiLean.OwnerMinimum.necessary
#print axioms AbiLean.OwnerMinimum.exit_necessary
#print axioms AbiLean.OwnerMinimum.blind
#print axioms AbiLean.OwnerMinimum.probe_minimum
#print axioms AbiLean.OwnerWitness.client
#print axioms AbiLean.OwnerWitness.info_ok
#print axioms AbiLean.OwnerWitness.checked
#print axioms AbiLean.OwnerWitness.ordered
#print axioms AbiLean.OwnerWitness.all_runs
#print axioms AbiLean.OwnerWitness.order_matters
#print axioms AbiLean.OwnerWitness.rescue
#print axioms AbiLean.OwnerWitness.collision
#print axioms AbiLean.OwnerWitness.no_detector
#print axioms AbiLean.OwnerWitness.split_values
#print axioms AbiLean.OwnerWitness.compensated
#print axioms AbiLean.OwnerWitness.sharp
