/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderSuite
import AbiLean.HeaderUnseen
import AbiLean.HeaderScalar
import Lean

/-! Check the transitive dependencies of every theorem in this stage. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.HeaderCheck,
    `AbiLean.HeaderClient,
    `AbiLean.HeaderContract,
    `AbiLean.HeaderElab,
    `AbiLean.HeaderExit,
    `AbiLean.HeaderInit,
    `AbiLean.HeaderLex,
    `AbiLean.HeaderParse,
    `AbiLean.HeaderPaths,
    `AbiLean.HeaderPrint,
    `AbiLean.HeaderRaw,
    `AbiLean.HeaderScalar,
    `AbiLean.HeaderSuite,
    `AbiLean.HeaderSyntax,
    `AbiLean.HeaderText,
    `AbiLean.HeaderUnseen,
    `AbiLean.HeaderWitness]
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

#print axioms AbiLean.HeaderText.header_iff
#print axioms AbiLean.HeaderElab.elab_iff
#print axioms AbiLean.HeaderRaw.file_iff
#print axioms AbiLean.HeaderRaw.project_iff
#print axioms AbiLean.HeaderContract.translation
#print axioms AbiLean.HeaderContract.certified
#print axioms AbiLean.HeaderCheck.inspect_iff
#print axioms AbiLean.HeaderCheck.supported_iff
#print axioms AbiLean.HeaderCheck.complete
#print axioms AbiLean.HeaderCheck.unique
#print axioms AbiLean.HeaderSuite.representative
#print axioms AbiLean.HeaderSuite.complete
#print axioms AbiLean.HeaderSuite.loss_iff
#print axioms AbiLean.HeaderUnseen.impossible
#print axioms AbiLean.HeaderExit.equality_iff
#print axioms AbiLean.HeaderScalar.attained_iff
#print axioms AbiLean.HeaderScalar.adaptive_iff
