/- SPDX-License-Identifier: Apache-2.0 -/
import OriginLimit
import AbiLean.OriginLoss
import OriginMatrix
import Lean

/-! Check the transitive dependencies of every theorem in this stage. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.OriginAlternate,
    `AbiLean.OriginLast,
    `AbiLean.OriginLoss,
    `AbiLean.OriginMapping,
    `AbiLean.OriginPlan,
    `AbiLean.OriginReceipt,
    `AbiLean.OriginStore,
    `AbiLean.OriginTag,
    `AbiLean.OriginTrace,
    `AbiLean.OriginUnique,
    `OriginClosed,
    `OriginViews,
    `OriginMatrix,
    `OriginLimit]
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

#print axioms AbiLean.OriginStore.denied
#print axioms AbiLean.OriginStore.both
#print axioms AbiLean.OriginStore.numbered
#print axioms AbiLean.OriginPlan.matched
#print axioms AbiLean.OriginTrace.render_iff
#print axioms AbiLean.OriginTrace.Lines.unique
#print axioms AbiLean.OriginReceipt.verify_iff
#print axioms AbiLean.OriginReceipt.Accepted.tape
#print axioms AbiLean.OriginMapping.realize
#print axioms AbiLean.OriginLast.unique
#print axioms AbiLean.OriginUnique.unique
#print axioms AbiLean.OriginClosed.through_stop
#print axioms AbiLean.OriginViews.exact_iff
#print axioms AbiLean.OriginViews.accepted
#print axioms AbiLean.OriginViews.lower
#print axioms AbiLean.OriginMatrix.unique
#print axioms AbiLean.OriginMatrix.check_iff
#print axioms AbiLean.OriginAlternate.metadata
#print axioms AbiLean.OriginLimit.exact_count
#print axioms AbiLean.OriginLimit.bits_iff
#print axioms AbiLean.OriginLimit.measured_iff
#print axioms AbiLean.OriginLoss.recover
#print axioms AbiLean.OriginLoss.sizes
#print axioms AbiLean.OriginLoss.pair_loss
#print axioms AbiLean.OriginLoss.exit_loss
#print axioms AbiLean.OriginLoss.changes
