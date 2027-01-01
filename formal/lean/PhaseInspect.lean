/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseProof
import Lean.Data.Json

/-! Compare final words at observed load addresses. This command reads
files and does not execute their code. Only open-page returns are
projected into JSON for the post-binding experiment. -/
open AbiLean
open Lean (Json toJson)

private def file (path : String) : IO RelayFiles.File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"expected file path, received {path}")
  return (name.toUTF8.data.toList,(← IO.FS.readBinFile path).data)

private def num (s : String) : IO Nat := do
  let some n := s.toNat? | throw (IO.userError s!"expected a natural number, got {s}")
  return n

private def changes (ps : List DataPlan.Patch) :=
  toJson (ps.map fun p => [p.addr,p.value])

private def report (h : AliasFiles.Host) (owner : RelayFiles.File)
    (extra : Option RelayFiles.File) (b : OwnerPlacement.Bases) (z : Nat) (raw : DsoLoad.Bytes) :
    Option Json := do
  let key ← OwnerModel.demand h
  let search := OwnerPath.two key.need (some owner) none
  let (t,r) ← PhaseProof.verify LiveInstall.normal PhaseCheck.ordinary
    h search extra b z PageModel.normal raw
  let some route := r.route | none
  let .returned x y code := r.event | none
  return Json.mkObj [("updates",changes t.setup),("writes",changes t.reloc.writes),
    ("exit",toJson code),("values",toJson [x,y]),
    ("route",.arr #[toJson route.a,toJson route.z,toJson route.p,toJson route.q])]

def main (args : List String) : IO UInt32 := do
  let [app,left,right,owner,earlier,bl,br,bd,bt,z,snapshot] := args
    | IO.eprintln "usage: PhaseInspect.lean -- APP LEFT RIGHT OWNER EXTRA_OR_DASH BL BR BD BT DEBUG SNAPSHOT"
      return 2
  try
    let h : AliasFiles.Host := ⟨(← IO.FS.readBinFile app).data,← file left,← file right⟩
    let extra ← if earlier = "-" then pure none else some <$> file earlier
    let b : OwnerPlacement.Bases := ⟨⟨← num bl,← num br,← num bd⟩,← num bt⟩
    let some out := report h (← file owner) extra b (← num z) (← IO.FS.readBinFile snapshot).data.toList
      | IO.eprintln "unsupported input, mismatched snapshot or no open-page return"
        return (1 : UInt32)
    IO.println out.compress
    return 0
  catch e =>
    IO.eprintln e
    return 2
