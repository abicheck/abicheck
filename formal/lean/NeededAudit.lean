/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededAlternatives
import AbiLean.NeededRecord
import AbiLean.NeededRelocation
import Lean

/-! Check transitive dependencies of all theorem declarations in the
two-call ELF development, including generated private declarations. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.FiniteViews, `AbiLean.GnuImage, `AbiLean.GnuTables,
    `AbiLean.NeededGraph, `AbiLean.NeededBinding, `AbiLean.NeededLink,
    `AbiLean.NeededPrefix, `AbiLean.NeededMachine, `AbiLean.NeededFiles,
    `AbiLean.NeededAgreement, `AbiLean.NeededRelocation, `AbiLean.NeededContract,
    `AbiLean.NeededCover, `AbiLean.NeededRecord, `AbiLean.NeededAlternatives]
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

#print axioms AbiLean.GnuImage.parse_iff
#print axioms AbiLean.GnuImage.read_bytes
#print axioms AbiLean.GnuImage.tag_bytes
#print axioms AbiLean.GnuImage.slice_fast
#print axioms AbiLean.GnuTables.executable_iff
#print axioms AbiLean.GnuTables.shared_iff
#print axioms AbiLean.NeededGraph.mem_order
#print axioms AbiLean.NeededGraph.order_nodup
#print axioms AbiLean.NeededBinding.install_perm
#print axioms AbiLean.NeededLink.complete
#print axioms AbiLean.NeededPrefix.commit_error
#print axioms AbiLean.NeededMachine.execute
#print axioms AbiLean.NeededFiles.unpack_iff
#print axioms AbiLean.NeededFiles.domain_iff
#print axioms AbiLean.NeededFiles.files_to_execution
#print axioms AbiLean.NeededFiles.relocation_execution
#print axioms AbiLean.NeededFiles.partial_update
#print axioms AbiLean.NeededFiles.seen_iff
#print axioms AbiLean.NeededFiles.binding_complete
#print axioms AbiLean.NeededFiles.replacement_complete
#print axioms AbiLean.NeededFiles.returned_readers
#print axioms AbiLean.NeededFiles.frozen_record
#print axioms AbiLean.NeededFiles.representatives
#print axioms AbiLean.NeededFiles.lower_bound
#print axioms AbiLean.NeededAlternatives.complete
#print axioms AbiLean.NeededAlternatives.compare_correct
#print axioms AbiLean.NeededAlternatives.small_comparison
#print axioms AbiLean.NeededAlternatives.recombination
