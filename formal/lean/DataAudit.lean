/- SPDX-License-Identifier: Apache-2.0 -/
import DataRealized
import DataSharp
import AbiLean.DataExit
import Lean

/-! Collect the transitive dependencies of all declarations proved in
the data modules, including generated auxiliary declarations. -/
open Lean

#eval show CoreM Unit from do
  let env ← getEnv
  let names := [`AbiLean.DataAgreement, `AbiLean.DataBound, `AbiLean.DataBytes,
    `AbiLean.DataCPU, `AbiLean.DataContract, `AbiLean.DataCover,
    `AbiLean.DataEdit, `AbiLean.DataExecution, `AbiLean.DataExit, `AbiLean.DataFiles,
    `AbiLean.DataImage, `AbiLean.DataLink, `AbiLean.DataMemory,
    `AbiLean.DataParse, `AbiLean.DataPlacement, `AbiLean.DataPlan,
    `AbiLean.DataPrefix, `AbiLean.DataRun, `AbiLean.DataSplice,
    `AbiLean.DataTables,
    `DataWitness, `DataRealized, `DataSharp]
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

#print axioms AbiLean.DataImage.parse_iff
#print axioms AbiLean.DataTables.Reader.glob_dat
#print axioms AbiLean.DataTables.Provider.relative
#print axioms AbiLean.DataFiles.parseBase_iff
#print axioms AbiLean.DataFiles.parseData_iff
#print axioms AbiLean.DataLink.binds_iff
#print axioms AbiLean.DataAgreement.domain_iff
#print axioms AbiLean.DataAgreement.inspect_iff
#print axioms AbiLean.DataPlan.byte_iff
#print axioms AbiLean.DataExecution.code_bytes
#print axioms AbiLean.DataRun.install_iff
#print axioms AbiLean.DataRun.all_orders
#print axioms AbiLean.DataRun.runs_iff
#print axioms AbiLean.DataRun.projection
#print axioms AbiLean.DataBytes.First.raw
#print axioms AbiLean.DataContract.binary_loss
#print axioms AbiLean.DataContract.loss
#print axioms AbiLean.DataContract.unique
#print axioms AbiLean.DataExit.loss
#print axioms AbiLean.DataBound.event_bound
#print axioms AbiLean.DataBound.status_bound
#print axioms AbiLean.DataEdit.every_word
#print axioms AbiLean.DataCover.lower
#print axioms AbiLean.DataWitness.necessary
#print axioms AbiLean.DataWitness.one_byte_collision
#print axioms AbiLean.DataWitness.all_executions
#print axioms AbiLean.DataWitness.full_minimum
#print axioms AbiLean.DataWitness.status_minimum
