/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedClient
import AbiLean.TimedTransfer
import AbiLean.TimedSnapshot
import AbiLean.TimedLoss
import AbiLean.TimedBreak
import TimedClosed
import Lean

/-! Check the transitive dependencies of every theorem in this stage. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.TimedBreak,
    `AbiLean.TimedContract,
    `AbiLean.TimedHistory,
    `AbiLean.TimedLookup,
    `AbiLean.TimedLoop,
    `AbiLean.TimedLoss,
    `AbiLean.TimedMemory,
    `AbiLean.TimedClient,
    `AbiLean.TimedBasis,
    `AbiLean.TimedSuite,
    `AbiLean.TimedObserved,
    `AbiLean.TimedPage,
    `AbiLean.TimedPayload,
    `AbiLean.TimedReader,
    `AbiLean.TimedRefresh,
    `AbiLean.TimedSession,
    `AbiLean.TimedSnapshot,
    `AbiLean.TimedState,
    `AbiLean.TimedTransfer,
    `AbiLean.TimedWords,
    `TimedClosed]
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

#print axioms AbiLean.TimedLookup.inspect_iff
#print axioms AbiLean.TimedLookup.Admitted.byte
#print axioms AbiLean.TimedSession.raw_iff
#print axioms AbiLean.TimedSession.Run.origin
#print axioms AbiLean.TimedSession.Run.live
#print axioms AbiLean.TimedTransfer.accept_iff
#print axioms AbiLean.TimedReader.combined_eq
#print axioms AbiLean.TimedSnapshot.Snapshot.exact
#print axioms AbiLean.TimedSnapshot.Rechecked.opened
#print axioms AbiLean.TimedContract.loss_iff
#print axioms AbiLean.TimedContract.complete
#print axioms AbiLean.TimedContract.necessary
#print axioms AbiLean.TimedObserved.covered
#print axioms AbiLean.TimedSuite.complete_iff
#print axioms AbiLean.TimedSuite.short_iff
#print axioms AbiLean.TimedBasis.exact_iff
#print axioms AbiLean.TimedClient.replay_iff
#print axioms AbiLean.TimedLoop.all_plans
#print axioms AbiLean.TimedLoss.different
#print axioms AbiLean.TimedRefresh.stable_iff
#print axioms AbiLean.TimedBreak.difference_iff
#print axioms AbiLean.TimedClosed.through_binding
