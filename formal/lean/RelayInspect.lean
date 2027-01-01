/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayFiles
import Lean.Data.Json

/-! The DSO path order supplies the relocation schedule. Global lookup
order is determined by the client's dependency graph. -/
open AbiLean RelayFiles RelayPatch
open Lean (Json toJson)

private def text (s : DsoLoad.Bytes) := (String.fromUTF8? ⟨s.toArray⟩).map Json.str

private def requester : Owner → Option Json
  | none => some (.str "client")
  | some name => text name

private def patch (p : Write) : Option Json := do
  return .arr #[← requester p.request.requester,← text p.request.entry.key.name,
    ← text p.target.owner,toJson p.request.entry.got,toJson p.target.sym.value]

private def describe (q : Reply) : Option Json := do
  let make := fun (status : String) (failed : Json) (ps : List Write) (values : List Nat)
      (exit : Option Nat) => do
    let patches ← ps.mapM patch
    return Json.mkObj [("status",.str status),("failed",failed),("patches",toJson patches),
      ("values",toJson values),("exit",toJson exit)]
  match q with
  | .dependency name => make "dependency" (← text name) [] [] none
  | .version (d,v) =>
    make "version" (.arr #[← requester d,← text v.owner,← text v.version]) [] [] none
  | .symbol prior bad =>
    make "symbol" (.arr #[← requester bad.requester,← text bad.entry.key.name,
      ← text bad.entry.key.version]) prior [] none
  | .ran ps r =>
    match r with
    | .cycleFirst => make "cycleFirst" .null ps [] none
    | .cycleSecond x => make "cycleSecond" .null ps [x] none
    | .returned x y => make "returned" .null ps [x,y] r.exitCode

private def readFile (path : String) : IO File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"expected a file path, received {path}")
  return (name.toUTF8.data.toList,(← IO.FS.readBinFile path).data)

def main (args : List String) : IO UInt32 := do
  let path :: rest := args
    | IO.eprintln "usage: lake env lean --run RelayInspect.lean -- CLIENT [DSO in relocation order ...]"
      return 2
  try
    let bytes := (← IO.FS.readBinFile path).data
    let files ← rest.mapM readFile
    let some report := (inspect bytes files).bind describe
      | IO.eprintln "unsupported ELF, schedule, instruction or non-UTF-8 name"
        return (1 : UInt32)
    IO.println report.compress
    return 0
  catch e =>
    IO.eprintln e
    return 2
