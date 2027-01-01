/- SPDX-License-Identifier: Apache-2.0 -/
import SealSharp
import AbiLean.SealFamilies
import AbiLean.SealNames
import Lean

/-! Audit the full transitive axiom set of every theorem, including
auxiliary declarations, in the startup-event and RELRO proofs. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.SealAccess, `AbiLean.SealAligned, `AbiLean.SealAtlas,
    `AbiLean.SealCertificate, `AbiLean.SealContract, `AbiLean.SealCount,
    `AbiLean.SealDomain, `AbiLean.SealFamilies, `AbiLean.SealLookup,
    `AbiLean.SealLoop, `AbiLean.SealMismatch, `AbiLean.SealNames,
    `AbiLean.SealOffsets,
    `AbiLean.SealOrder, `AbiLean.SealProjection, `AbiLean.SealRange,
    `AbiLean.SealReceipt, `AbiLean.SealRights, `AbiLean.SealRun,
    `AbiLean.SealScript, `AbiLean.SealText, `AbiLean.SealTranscript,
    `SealGuard, `SealMinimum, `SealExamples,
    `SealClosed, `SealSharp]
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

#print axioms AbiLean.SealRange.inspect_iff
#print axioms AbiLean.SealRange.Layout.byte_iff
#print axioms AbiLean.SealDomain.domain_iff
#print axioms AbiLean.SealLookup.matches_tape
#print axioms AbiLean.SealLoop.run_iff
#print axioms AbiLean.SealLoop.finite
#print axioms AbiLean.SealLoop.preserves
#print axioms AbiLean.SealLoop.outcome
#print axioms AbiLean.SealOrder.position_iff
#print axioms AbiLean.SealOrder.check_iff
#print axioms AbiLean.SealOrder.recoverable_iff
#print axioms AbiLean.SealScript.closures
#print axioms AbiLean.SealAccess.check_iff
#print axioms AbiLean.SealAccess.rejected_iff
#print axioms AbiLean.SealAccess.first_rejected
#print axioms AbiLean.SealRights.safe
#print axioms AbiLean.SealRun.agreement
#print axioms AbiLean.SealCertificate.projection
#print axioms AbiLean.SealCertificate.coverage
#print axioms AbiLean.SealCertificate.ordered_iff
#print axioms AbiLean.SealCertificate.previous_iff
#print axioms AbiLean.SealCount.enumerated
#print axioms AbiLean.SealProjection.histories
#print axioms AbiLean.SealProjection.same_bytes
#print axioms AbiLean.SealProjection.ten
#print axioms AbiLean.SealProjection.cover
#print axioms AbiLean.SealAtlas.same_iff
#print axioms AbiLean.SealMismatch.loss
#print axioms AbiLean.SealMismatch.realized
#print axioms AbiLean.SealContract.pair_loss
#print axioms AbiLean.SealContract.exit_loss
#print axioms AbiLean.SealFamilies.reduce
#print axioms AbiLean.SealFamilies.guarantee
#print axioms AbiLean.SealFamilies.possibility
#print axioms AbiLean.SealOffsets.align_iff
#print axioms AbiLean.SealOffsets.Aligned.mark_iff
#print axioms AbiLean.SealOffsets.split_write
#print axioms AbiLean.SealReceipt.verify_iff
#print axioms AbiLean.SealText.matches_iff
#print axioms AbiLean.SealText.at_seal
#print axioms AbiLean.SealTranscript.verify_iff
#print axioms AbiLean.SealNames.verify_iff
#print axioms AbiLean.SealGuard.deployment
#print axioms AbiLean.SealExamples.all_kinds
#print axioms AbiLean.SealClosed.realized_iff
#print axioms AbiLean.SealClosed.lower
#print axioms AbiLean.SealClosed.all_pairs
#print axioms AbiLean.SealClosed.necessary
#print axioms AbiLean.SealClosed.exit_necessary
#print axioms AbiLean.SealSharp.changed
#print axioms AbiLean.SealSharp.necessary
#print axioms AbiLean.SealSharp.inputs_lower
#print axioms AbiLean.SealSharp.unchanged
