/- SPDX-License-Identifier: Apache-2.0 -/
import PageMinimum
import AbiLean.PageCertificate
import AbiLean.PageOrder
import Lean

/-! Collect the transitive dependencies of all declarations proved in
the page modules, including generated auxiliary declarations. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.PageAlternatives, `AbiLean.PageBound, `AbiLean.PageCPU,
    `AbiLean.PageCertificate, `AbiLean.PageContract, `AbiLean.PageExecution, `AbiLean.PageExit,
    `AbiLean.PageFiles, `AbiLean.PageGroups, `AbiLean.PageImage,
    `AbiLean.PageModel, `AbiLean.PageModes, `AbiLean.PageOrder,
    `AbiLean.PagePlacement, `AbiLean.PageRead, `AbiLean.PageRefinement,
    `AbiLean.PageTables, `AbiLean.PageViews, `PageWitness,
    `PageRealized, `PageMinimum]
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

#print axioms AbiLean.PageImage.parse_iff
#print axioms AbiLean.PageImage.Profile.byte_iff
#print axioms AbiLean.PageRead.fault_iff
#print axioms AbiLean.PageRead.shared
#print axioms AbiLean.PageOrder.invariant_iff
#print axioms AbiLean.PageOrder.swap_iff
#print axioms AbiLean.PageOrder.stable_iff
#print axioms AbiLean.PageFiles.parseData_iff
#print axioms AbiLean.PageFiles.install_iff
#print axioms AbiLean.PageModel.domain_iff
#print axioms AbiLean.PageModel.inspect_iff
#print axioms AbiLean.PageCPU.Trap.no_exit
#print axioms AbiLean.PageExecution.observed_iff
#print axioms AbiLean.PageExecution.no_divergence
#print axioms AbiLean.PageCertificate.coverage
#print axioms AbiLean.PageCertificate.inclusion_loss
#print axioms AbiLean.PageCertificate.binding
#print axioms AbiLean.PageCertificate.pair_loss
#print axioms AbiLean.PageCertificate.exit_loss
#print axioms AbiLean.PageExecution.all_orders
#print axioms AbiLean.PageExecution.runs_iff
#print axioms AbiLean.PageExecution.projection
#print axioms AbiLean.PageRefinement.run
#print axioms AbiLean.PageContract.Changed.sources
#print axioms AbiLean.PageContract.loss
#print axioms AbiLean.PageContract.unique
#print axioms AbiLean.PageExit.loss_any
#print axioms AbiLean.PageExit.unique_any
#print axioms AbiLean.PageExit.hidden_iff
#print axioms AbiLean.PageModes.classify
#print axioms AbiLean.PageModes.five_needed
#print axioms AbiLean.PageAlternatives.loss
#print axioms AbiLean.PageAlternatives.same_iff
#print axioms AbiLean.PageBound.event_bound
#print axioms AbiLean.PageViews.code_iff
#print axioms AbiLean.PageWitness.checked
#print axioms AbiLean.PageWitness.necessary
#print axioms AbiLean.PageWitness.exit_necessary
#print axioms AbiLean.PageWitness.zero_fill_collision
#print axioms AbiLean.PageWitness.provenance
#print axioms AbiLean.PageWitness.address_matters
#print axioms AbiLean.PageWitness.minimum
#print axioms AbiLean.PageWitness.group_minimum
