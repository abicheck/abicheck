/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveTrace
import AbiLean.AliasJson

/-! Inspect the live relocation loop at fixed test addresses.
A dash denotes absence. This program reads files without executing them. -/
open AbiLean OwnerModel
open Lean (Json toJson)

private def file (path : String) : IO RelayFiles.File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"expected file path, received {path}")
  return (name.toUTF8.data.toList,(← IO.FS.readBinFile path).data)

private def optionalFile (path : String) : IO (Option RelayFiles.File) := do
  if path = "-" then return none
  return some (← file path)

private def placement : OwnerPlacement.Bases :=
  ⟨⟨0x402000,0x404000,0x406000⟩,0x40a000⟩

example : OwnerPlacement.Placed placement := by decide +kernel

private def stop : LiveTrace.Trace → String
  | none => "dependency"
  | some t => match t.stop with
    | .version => "version"
    | .missingPeer => "missingPeer"
    | .missingSlot => "missingSlot"
    | .ready _ _ => "ready"

private def report (h : AliasFiles.Host) (early late pre : Option RelayFiles.File) :
    Option Json := do
  let r ← demand h
  let s := OwnerPath.two r.need early late
  let (trace,a) ← LiveTrace.inspect LiveInstall.normal h s pre PageModel.normal placement
  let patches := (trace.map (·.writes)).getD []
  let writes := patches.map fun p => [p.addr,p.value]
  let route := match a.route with
    | none => Json.null
    | some v => Json.arr #[toJson v.a,toJson v.z,toJson v.p,toJson v.q]
  let rows ← PageModel.modes.mapM fun m => do
    let y ← OwnerSearch.inspect h s pre m
    guard (y.route = a.route)
    return (AliasJson.label m, AliasJson.describe y.event)
  return Json.mkObj [("route",route),("expected",Json.mkObj rows),
    ("writes",toJson writes),("stop",toJson (stop trace))]

def main (args : List String) : IO UInt32 := do
  let [app,left,right,early,late,pre] := args
    | IO.eprintln "usage: lake env lean --run LiveInspect.lean -- CLIENT LEFT RIGHT EARLY LATE PRE"
      return 2
  try
    let h : AliasFiles.Host := ⟨(← IO.FS.readBinFile app).data,← file left,← file right⟩
    let some observed := report h (← optionalFile early) (← optionalFile late) (← optionalFile pre)
      | IO.eprintln "unsupported ELF, instruction, mapping or metadata layout"
        return (1 : UInt32)
    IO.println observed.compress
    return 0
  catch e =>
    IO.eprintln e
    return 2
