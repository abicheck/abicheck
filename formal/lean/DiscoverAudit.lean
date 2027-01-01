/- SPDX-License-Identifier: Apache-2.0 -/
import DiscoverRename
import Lean

/-! Check the transitive dependencies of every theorem in this stage. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.DiscoverCheck, `AbiLean.DiscoverContract, `AbiLean.DiscoverFormat,
    `AbiLean.DiscoverImages, `AbiLean.DiscoverLimit, `AbiLean.DiscoverMap,
    `AbiLean.DiscoverMemory, `AbiLean.DiscoverOverlay, `AbiLean.DiscoverPlan,
    `AbiLean.DiscoverSearch, `AbiLean.DiscoverStrace, `AbiLean.DiscoverTape,
    `AbiLean.DiscoverTranscript, `DiscoverKinds, `DiscoverPinned,
    `DiscoverClosed, `DiscoverMismatch, `DiscoverAmbiguity,
    `DiscoverIdentity, `AbiLean.DiscoverFootprint, `AbiLean.DiscoverWindows,
    `AbiLean.DiscoverExit, `DiscoverPayload, `DiscoverBits, `DiscoverExact,
    `AbiLean.DiscoverHandles, `DiscoverRename]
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

#print axioms AbiLean.DiscoverSearch.attempts_iff
#print axioms AbiLean.DiscoverSearch.last_iff
#print axioms AbiLean.DiscoverSearch.family_iff
#print axioms AbiLean.DiscoverLimit.outside
#print axioms AbiLean.DiscoverMap.decode_iff
#print axioms AbiLean.DiscoverMap.Geometry.bytes
#print axioms AbiLean.DiscoverOverlay.check_iff
#print axioms AbiLean.DiscoverOverlay.Profile.projected
#print axioms AbiLean.DiscoverOverlay.Profile.maps
#print axioms AbiLean.DiscoverImages.inspect_iff
#print axioms AbiLean.DiscoverMemory.linked
#print axioms AbiLean.DiscoverMemory.Agreement.after
#print axioms AbiLean.DiscoverMemory.captured
#print axioms AbiLean.DiscoverTape.matches_iff
#print axioms AbiLean.DiscoverTape.witness
#print axioms AbiLean.DiscoverStrace.parse_iff
#print axioms AbiLean.DiscoverStrace.ignored_iff
#print axioms AbiLean.DiscoverStrace.Lines.accounting
#print axioms AbiLean.DiscoverFormat.path_chosen
#print axioms AbiLean.DiscoverPlan.plan_iff
#print axioms AbiLean.DiscoverPlan.tried
#print axioms AbiLean.DiscoverTranscript.verify_iff
#print axioms AbiLean.DiscoverTranscript.previous
#print axioms AbiLean.DiscoverCheck.verify_iff
#print axioms AbiLean.DiscoverCheck.Certified.attempts
#print axioms AbiLean.DiscoverCheck.Certified.first
#print axioms AbiLean.DiscoverContract.pair_loss
#print axioms AbiLean.DiscoverContract.exit_loss
#print axioms AbiLean.DiscoverKinds.shape
#print axioms AbiLean.DiscoverKinds.exact_iff
#print axioms AbiLean.DiscoverPinned.mapped
#print axioms AbiLean.DiscoverPinned.names
#print axioms AbiLean.DiscoverClosed.memory
#print axioms AbiLean.DiscoverClosed.accept
#print axioms AbiLean.DiscoverClosed.exact_iff
#print axioms AbiLean.DiscoverClosed.lower
#print axioms AbiLean.DiscoverMismatch.loss
#print axioms AbiLean.DiscoverMismatch.necessary
#print axioms AbiLean.DiscoverMismatch.cover
#print axioms AbiLean.DiscoverMismatch.cause_cover
#print axioms AbiLean.DiscoverMismatch.inputs_lower
#print axioms AbiLean.DiscoverMismatch.changes_lower
#print axioms AbiLean.DiscoverAmbiguity.distinct
#print axioms AbiLean.DiscoverAmbiguity.collision
#print axioms AbiLean.DiscoverIdentity.changed
#print axioms AbiLean.DiscoverIdentity.no_receipt_decision
#print axioms AbiLean.DiscoverIdentity.measure_iff
#print axioms AbiLean.DiscoverIdentity.byte
#print axioms AbiLean.DiscoverIdentity.enough
#print axioms AbiLean.DiscoverFootprint.pointwise_iff
#print axioms AbiLean.DiscoverFootprint.mem_iff
#print axioms AbiLean.DiscoverFootprint.aliases
#print axioms AbiLean.DiscoverFootprint.minimal
#print axioms AbiLean.DiscoverFootprint.necessary
#print axioms AbiLean.DiscoverWindows.linked
#print axioms AbiLean.DiscoverWindows.Verified.fetch_iff
#print axioms AbiLean.DiscoverWindows.Verified.minimal
#print axioms AbiLean.DiscoverWindows.Verified.capture_iff
#print axioms AbiLean.DiscoverExit.verify_iff
#print axioms AbiLean.DiscoverExit.before_exit
#print axioms AbiLean.DiscoverExit.executed
#print axioms AbiLean.DiscoverPayload.untouched
#print axioms AbiLean.DiscoverPayload.collision
#print axioms AbiLean.DiscoverPayload.matches_iff
#print axioms AbiLean.DiscoverPayload.exact_count
#print axioms AbiLean.DiscoverBits.trace_iff
#print axioms AbiLean.DiscoverBits.bits_iff
#print axioms AbiLean.DiscoverBits.first
#print axioms AbiLean.DiscoverExact.edit_iff
#print axioms AbiLean.DiscoverExact.any_iff
#print axioms AbiLean.DiscoverExact.exact_count
#print axioms AbiLean.DiscoverExact.no_receipt_decision
#print axioms AbiLean.DiscoverExact.bits_iff
#print axioms AbiLean.DiscoverExecution.through_exit
#print axioms AbiLean.DiscoverHandles.handle_stable
#print axioms AbiLean.DiscoverHandles.map_stable
#print axioms AbiLean.DiscoverHandles.opened_image
#print axioms AbiLean.DiscoverHandles.rename
#print axioms AbiLean.DiscoverHandles.replay_iff
#print axioms AbiLean.DiscoverRename.replaced
