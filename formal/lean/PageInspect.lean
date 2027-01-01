/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageModes
import Lean.Data.Json

/-! Read the four ELF inputs without executing them. The native signal
probe reports addresses relative to read_a and to the owning DSO. -/
open AbiLean PageModel
open Lean (Json toJson)

private def describe : Event → Json
  | .dependency => Json.mkObj [("status",.str "dependency")]
  | .version => Json.mkObj [("status",.str "version")]
  | .symbol => Json.mkObj [("status",.str "symbol")]
  | .ran (.returned x y code) =>
    Json.mkObj [("status",.str "returned"),("values",toJson [x,y]),("exit",toJson code)]
  | .ran (.fault pc address index why) =>
    let reason := match why with
      | .unmapped => "unmapped"
      | .protectedPage => "protected"
    Json.mkObj [("status",.str "fault"),("pc",toJson pc),("offset",toJson address),
      ("index",toJson index),("reason",.str reason)]

private def file (path : String) : IO RelayFiles.File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"expected a file path, received {path}")
  return (name.toUTF8.data.toList,(← IO.FS.readBinFile path).data)

private def report (h : DataFiles.Host) (d : RelayFiles.File) : Option Json := do
  let entries ← PageModes.choices.mapM fun m => do
    let slot := match m.slot with
      | none => ""
      | some .protectedPage => "protectSlot"
      | some .unmapped => "unmapSlot"
    let last := match m.data with
      | none => ""
      | some .protectedPage => "protectData"
      | some .unmapped => "unmapData"
    let label := if slot.isEmpty then (if last.isEmpty then "open" else last)
                 else if last.isEmpty then slot else slot ++ "+" ++ last
    return (label, describe (← inspect h (some d) m))
  return Json.mkObj entries

def main (args : List String) : IO UInt32 := do
  let [app,left,right,owner] := args
    | IO.eprintln "usage: lake env lean --run PageInspect.lean -- CLIENT LEFT RIGHT SHARED"
      return 2
  try
    let h : DataFiles.Host := ⟨(← IO.FS.readBinFile app).data,← file left,← file right⟩
    let some observed := report h (← file owner)
      | IO.eprintln "unsupported ELF, instruction or mapping"
        return (1 : UInt32)
    IO.println observed.compress
    return 0
  catch e =>
    IO.eprintln e
    return 2
