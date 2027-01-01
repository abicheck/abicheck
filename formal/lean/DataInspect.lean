/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataFiles
import Lean.Data.Json

/-! Compare ELF-derived observations with independently recorded runs.
Absence of the last file models an unavailable transitive dependency. -/
open AbiLean DataFiles
open Lean (Json toJson)

private def text (s : DsoLoad.Bytes) := (String.fromUTF8? ⟨s.toArray⟩).map Json.str

private def describe (q : Event) : Option Json := do
  let make := fun (status : String) (failed : Json) (values : List Nat) (exit : Option Nat) =>
    Json.mkObj [("status",.str status),("failed",failed),
      ("values",toJson values),("exit",toJson exit)]
  match q with
  | .dependency name => return make "dependency" (← text name) [] none
  | .version a b v => return make "version" (.arr #[← text a,← text b,← text v]) [] none
  | .symbol a b v => return make "symbol" (.arr #[← text a,← text b,← text v]) [] none
  | .returned x y => return make "returned" .null [x,y] (some (NeededMachine.result x y % 256))

private def readFile (path : String) : IO RelayFiles.File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"expected a file path, received {path}")
  return (name.toUTF8.data.toList,(← IO.FS.readBinFile path).data)

def main (args : List String) : IO UInt32 := do
  let path :: left :: right :: more := args
    | IO.eprintln "usage: lake env lean --run DataInspect.lean -- CLIENT LEFT RIGHT [SHARED]"
      return 2
  if more.length > 1 then
    IO.eprintln "at most one data DSO is supported"
    return 2
  try
    let h : Host := ⟨(← IO.FS.readBinFile path).data,← readFile left,← readFile right⟩
    let d ← more.head?.mapM readFile
    let some report := (inspect h d).bind describe
      | IO.eprintln "unsupported ELF, instruction or non-UTF-8 name"
        return (1 : UInt32)
    IO.println report.compress
    return 0
  catch e =>
    IO.eprintln e
    return 2
