/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeOrder
import AbiLean.DsoScopeSharp
import AbiLean.ReturnLimits
import Lean

/-! Audit all theorem declarations, including generated auxiliaries, of
the loader extension and the return limits. Dependencies are transitive.
Import only the closure being audited so unrelated modules do not enter
the result. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.DsoTables, `AbiLean.DsoImageSpec, `AbiLean.DsoTableSpec,
    `AbiLean.DsoScope, `AbiLean.DsoScopeSpec, `AbiLean.DsoScopeSingleton,
    `AbiLean.DsoScopeRun, `AbiLean.DsoScopeCompleteness, `AbiLean.DsoScopeDomain,
    `AbiLean.DsoScopeAgreement, `AbiLean.DsoAlternatives, `AbiLean.DsoScopeExamples,
    `AbiLean.DsoScopeOrder, `AbiLean.DsoScopeCover, `AbiLean.DsoScopeSharp,
    `AbiLean.ReturnLimits]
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

#print axioms AbiLean.DsoImageSpec.parse_iff
#print axioms AbiLean.DsoImageSpec.Layout.file_byte
#print axioms AbiLean.DsoTableSpec.need_iff
#print axioms AbiLean.DsoTableSpec.provide_iff
#print axioms AbiLean.DsoScope.inspect_singleton
#print axioms AbiLean.DsoScope.link_iff
#print axioms AbiLean.DsoScope.all_inputs
#print axioms AbiLean.DsoScope.files_to_execution
#print axioms AbiLean.DsoScope.observes_iff
#print axioms AbiLean.DsoScope.binding_complete
#print axioms AbiLean.DsoScope.witness_iff
#print axioms AbiLean.DsoScope.replacement_complete
#print axioms AbiLean.DsoScope.mismatch_iff
#print axioms AbiLean.DsoScope.terminates
#print axioms AbiLean.DsoScope.Preserves.trans
#print axioms AbiLean.DsoScope.alternatives_complete
#print axioms AbiLean.DsoScope.batch_domain
#print axioms AbiLean.DsoScope.batch_correct
#print axioms AbiLean.DsoScopeOrder.reorder
#print axioms AbiLean.DsoScopeOrder.no_cutoff
#print axioms AbiLean.DsoScopeOrder.directional
#print axioms AbiLean.DsoScope.view_cover
#print axioms AbiLean.DsoScope.representatives
#print axioms AbiLean.DsoScope.small_comparison
#print axioms AbiLean.DsoScopeSharp.minimal
#print axioms AbiLean.DsoScopeSharp.exit_collision
#print axioms AbiLean.ReturnLimits.no_exact_certificates
#print axioms AbiLean.ReturnLimits.missed_break
#print axioms AbiLean.ReturnLimits.transfer
#print axioms AbiLean.ReturnLimits.FiniteMachine.finite_certificates
#print axioms AbiLean.ReturnLimits.FiniteMachine.decide_divergence
