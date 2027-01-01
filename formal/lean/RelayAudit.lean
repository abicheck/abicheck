/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayLocal
import Lean

/-! Collect the transitive dependencies of all declarations proved in
the relay modules, including generated auxiliary declarations. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.RelayAddress, `AbiLean.RelayAgreement, `AbiLean.RelayAlternatives,
    `AbiLean.RelayBounds, `AbiLean.RelayCPU, `AbiLean.RelayCalls,
    `AbiLean.RelayClient, `AbiLean.RelayCode, `AbiLean.RelayContract,
    `AbiLean.RelayCover, `AbiLean.RelayDeployment, `AbiLean.RelayExecution,
    `AbiLean.RelayFiles, `AbiLean.RelayImages, `AbiLean.RelayInstructions,
    `AbiLean.RelayLink, `AbiLean.RelayLocal, `AbiLean.RelayOrder,
    `AbiLean.RelayPatch, `AbiLean.RelayPhysical, `AbiLean.RelayReflection,
    `AbiLean.RelaySemantics, `AbiLean.RelayTables, `AbiLean.RelayWalk]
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

#print axioms AbiLean.RelayTables.relay_iff
#print axioms AbiLean.RelayTables.Forwarder.symbol_rows
#print axioms AbiLean.RelayLink.complete
#print axioms AbiLean.RelayPatch.error_iff
#print axioms AbiLean.RelayLink.same_stage
#print axioms AbiLean.RelayFiles.parseApp_iff
#print axioms AbiLean.RelayFiles.LoadedSegment.header
#print axioms AbiLean.RelayFiles.load_pages_disjoint
#print axioms AbiLean.RelayFiles.Inputs.initial_bytes
#print axioms AbiLean.RelayFiles.physical_slot_iff
#print axioms AbiLean.RelayFiles.physical_partial
#print axioms AbiLean.RelayFiles.physical_reorder
#print axioms AbiLean.RelayWalk.infinite_iff_cycle
#print axioms AbiLean.RelayFiles.step_iff
#print axioms AbiLean.RelayFiles.domain_iff
#print axioms AbiLean.RelayFiles.all_inputs
#print axioms AbiLean.RelayFiles.seen_iff
#print axioms AbiLean.RelayFiles.transfer_pair
#print axioms AbiLean.RelayFiles.files_to_execution
#print axioms AbiLean.RelayFiles.Executed.exit_iff
#print axioms AbiLean.RelayFiles.Executed.diverges_iff
#print axioms AbiLean.RelayFiles.execution_iff
#print axioms AbiLean.RelayFiles.execution_reorder
#print axioms AbiLean.RelayFiles.runs_at_iff
#print axioms AbiLean.RelayFiles.physical_inspection
#print axioms AbiLean.RelayFiles.replacement
#print axioms AbiLean.RelayContract.witness_iff
#print axioms AbiLean.RelayContract.binding_complete
#print axioms AbiLean.RelayContract.behavior_complete
#print axioms AbiLean.RelayContract.replacement_complete
#print axioms AbiLean.RelayFiles.representatives
#print axioms AbiLean.RelayFiles.lower_bound
#print axioms AbiLean.RelayContract.local_iff
#print axioms AbiLean.RelayContract.local_diagnosis
#print axioms AbiLean.RelayContract.placed_replacement
#print axioms AbiLean.RelayAlternatives.cycle_recombination
#print axioms AbiLean.RelayAlternatives.placed_complete
#print axioms AbiLean.RelayAlternatives.complete
#print axioms AbiLean.RelayAlternatives.compare_correct
#print axioms AbiLean.RelayAlternatives.small_comparison
