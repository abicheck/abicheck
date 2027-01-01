/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasProbes
import AbiLean.AliasJson

/-! Read the four ELF inputs without executing them. The native signal
probe reports addresses relative to the live reader entry and to the owning DSO. -/
open AbiLean AliasModel
open Lean (Json toJson)

private def file (path : String) : IO RelayFiles.File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"expected a file path, received {path}")
  return (name.toUTF8.data.toList,(← IO.FS.readBinFile path).data)

private def report (h : DataFiles.Host) (d : Option RelayFiles.File)
    (predict : Bool) : Option Json := do
  let (modes,read) ← if predict then do
      let opened ← inspect h d PageModel.normal
      let closed ← inspect h d AliasProbes.boundary
      pure (PageModes.choices, fun m => some (AliasProbes.predict opened closed m))
    else pure (PageModel.modes,inspect h d)
  let entries ← modes.mapM fun m => do
    return (AliasJson.label m, AliasJson.describe (← read m))
  return Json.mkObj entries

def main (args : List String) : IO UInt32 := do
  let predict := args.head? == some "--predict"
  let [app,left,right,owner] := if predict then args.drop 1 else args
    | IO.eprintln "usage: lake env lean --run AliasInspect.lean -- [--predict] CLIENT LEFT RIGHT SHARED"
      return 2
  try
    let h : DataFiles.Host := ⟨(← IO.FS.readBinFile app).data,← file left,← file right⟩
    let candidate ← if owner = "-" then pure none else some <$> file owner
    let some observed := report h candidate predict
      | IO.eprintln "unsupported ELF, instruction or mapping"
        return (1 : UInt32)
    IO.println observed.compress
    return 0
  catch e =>
    IO.eprintln e
    return 2
