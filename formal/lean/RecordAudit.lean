/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordAgreement
import AbiLean.RecordFamily
import Lean

/-! Check the transitive dependencies of every theorem in this stage. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.RecordAgreement,
    `AbiLean.RecordBounds,
    `AbiLean.RecordBuild,
    `AbiLean.RecordBytes,
    `AbiLean.RecordContexts,
    `AbiLean.RecordFamily,
    `AbiLean.RecordLP64,
    `AbiLean.RecordLayout,
    `AbiLean.RecordLink,
    `AbiLean.RecordLoss,
    `AbiLean.RecordOffset,
    `AbiLean.RecordPath,
    `AbiLean.RecordPolicy,
    `AbiLean.RecordSource,
    `AbiLean.RecordTree,
    `AbiLean.RecordTypes]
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

#print axioms AbiLean.RecordBounds.admitted_iff
#print axioms AbiLean.RecordLP64.initialized
#print axioms AbiLean.RecordTree.contextual
#print axioms AbiLean.RecordOffset.selected_iff
#print axioms AbiLean.RecordSource.derive_iff
#print axioms AbiLean.RecordSource.Source.read
#print axioms AbiLean.RecordBytes.typed_shape
#print axioms AbiLean.RecordLink.cross
#print axioms AbiLean.RecordBuild.check_iff
#print axioms AbiLean.RecordBuild.Checks.rebuilt
#print axioms AbiLean.RecordBuild.Checks.frozen
#print axioms AbiLean.RecordLoss.complete
#print axioms AbiLean.RecordLoss.masked
#print axioms AbiLean.RecordPolicy.translation
#print axioms AbiLean.RecordPolicy.complete
#print axioms AbiLean.RecordAgreement.accepted
#print axioms AbiLean.RecordAgreement.certified
#print axioms AbiLean.RecordAgreement.complete
#print axioms AbiLean.RecordContexts.fixed
#print axioms AbiLean.RecordFamily.full_iff
#print axioms AbiLean.RecordFamily.status_iff
#print axioms AbiLean.RecordFamily.checked_iff
#print axioms AbiLean.RecordFamily.uniform_full_iff
#print axioms AbiLean.RecordFamily.uniform_status_iff
