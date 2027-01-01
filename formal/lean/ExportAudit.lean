/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportReplay
import Lean

/-! Check the transitive dependencies of every theorem in this stage. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.ExportAdapter,
    `AbiLean.ExportAgreement,
    `AbiLean.ExportBoundary,
    `AbiLean.ExportBuild,
    `AbiLean.ExportCPU,
    `AbiLean.ExportLink,
    `AbiLean.ExportLoss,
    `AbiLean.ExportMemory,
    `AbiLean.ExportParse,
    `AbiLean.ExportPolicy,
    `AbiLean.ExportReplay,
    `AbiLean.ExportTables]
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

#print axioms AbiLean.ExportAdapter.check_iff
#print axioms AbiLean.ExportAdapter.Corresponds.injective
#print axioms AbiLean.ExportTables.Exports.admission
#print axioms AbiLean.ExportTables.Exports.resolution
#print axioms AbiLean.ExportTables.Imports.glob_dat
#print axioms AbiLean.ExportCPU.execute
#print axioms AbiLean.ExportMemory.physical
#print axioms AbiLean.ExportAgreement.accepted
#print axioms AbiLean.ExportLink.resolved_iff
#print axioms AbiLean.ExportLink.physical
#print axioms AbiLean.ExportLink.returns_iff
#print axioms AbiLean.ExportPolicy.rebuilt
#print axioms AbiLean.ExportPolicy.translation
#print axioms AbiLean.ExportLoss.diagnose_iff
#print axioms AbiLean.ExportLoss.unique
#print axioms AbiLean.ExportBoundary.maximum
#print axioms AbiLean.ExportBoundary.certified
#print axioms AbiLean.ExportBoundary.complete
#print axioms AbiLean.ExportReplay.validate
