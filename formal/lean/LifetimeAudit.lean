/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeGap
import AbiLean.LifetimeDiagnose
import AbiLean.LifetimeStream
import LifetimeClosed
import Lean

/-! Check the transitive dependencies of every theorem in this stage. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.LifetimeChange,
    `AbiLean.LifetimeDiagnose,
    `AbiLean.LifetimeStream,
    `AbiLean.LifetimeCheck,
    `AbiLean.LifetimeEvidence,
    `AbiLean.LifetimeFootprint,
    `AbiLean.LifetimeGap,
    `AbiLean.LifetimeHandles,
    `AbiLean.LifetimeInterval,
    `AbiLean.LifetimeLog,
    `AbiLean.LifetimeOverlay,
    `AbiLean.LifetimePage,
    `AbiLean.LifetimePatches,
    `AbiLean.LifetimeReceipt,
    `AbiLean.LifetimeRules,
    `AbiLean.LifetimeSymbolic,
    `AbiLean.LifetimeVM,
    `AbiLean.LifetimeWindows,
    `LifetimeClosed]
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

#print axioms AbiLean.LifetimeHandles.Run.origin
#print axioms AbiLean.LifetimeRules.observe_iff
#print axioms AbiLean.LifetimeSymbolic.substitute
#print axioms AbiLean.LifetimeReceipt.verify_iff
#print axioms AbiLean.LifetimeReceipt.necessary
#print axioms AbiLean.LifetimeCheck.compare_iff
#print axioms AbiLean.LifetimeCheck.differs
#print axioms AbiLean.LifetimeChange.necessary
#print axioms AbiLean.LifetimeInterval.verified
#print axioms AbiLean.LifetimeGap.no_decision
#print axioms AbiLean.LifetimeGap.bits_iff
#print axioms AbiLean.LifetimeOverlay.byte_iff
#print axioms AbiLean.LifetimeFootprint.minimum
#print axioms AbiLean.LifetimeWindows.windows_iff
#print axioms AbiLean.LifetimeWindows.minimum
#print axioms AbiLean.LifetimeClosed.through_stop
#print axioms AbiLean.LifetimeDiagnose.pair_iff
#print axioms AbiLean.LifetimeDiagnose.restored_iff
#print axioms AbiLean.LifetimeStream.legal_iff
#print axioms AbiLean.LifetimeStream.failure
#print axioms AbiLean.LifetimeStream.no_loss_certificate
#print axioms AbiLean.LifetimeStream.bounded
