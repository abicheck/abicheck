/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverExit
import Lean.Data.Json

/-! Read archived inputs and evidence. All addresses and paths in the
diagnostics are treated as data, never as requests to open another file. -/
open AbiLean
open Lean (Json toJson)
open DiscoverFormat (Context need)
open DiscoverTranscript (Evidence)

private def file (path : String) : IO RelayFiles.File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError "expected file path")
  return (SealNames.bytes name,(← IO.FS.readBinFile path).data)

private def candidate (path : String) : IO (Option RelayFiles.File) := do
  if path = "-" then return none
  return some (← file path)

private def num (s : String) : IO Nat := do
  let some n := s.toNat? | throw (IO.userError "expected decimal integer")
  return n

private def view : AliasModel.Event → Option (String × List Nat)
  | .dependency => some ("dependency",[])
  | .version => some ("version",[])
  | .missingPeer => some ("missingPeer",[])
  | .missingSlot => some ("missingSlot",[])
  | .returned a z _ => some ("ready",[a,z])
  | _ => none

private def op : SealOffsets.Op → String
  | .inl n => toString n
  | .inr (a,n) => s!"{a}:{n}"

private def inspect (c : Context) (host : AliasFiles.Host) (s : OwnerPath.Search)
    (pre : Option RelayFiles.File) (b : OwnerPlacement.Bases) (e : Evidence) : Option Json := do
  let r ← DiscoverExit.verify c host s pre b 0 e
  let t ← DiscoverStrace.parse b r.event e.trace
  let (stop,values) ← view r.event
  let files := DiscoverTape.recorded t
  let plan ← DiscoverPlan.plan c host s pre b
  return Json.mkObj [("winner",toJson (DiscoverSearch.winner s need)),
    ("preload",toJson pre.isSome),("stop",toJson stop),("values",toJson values),
    ("attempts",toJson ((DiscoverSearch.attempts s need).map Prod.fst)),
    ("ops",toJson (String.intercalate "," ((DiscoverTape.ops t).map op))),
    ("file_ops",toJson files.length),("prefix_bytes",toJson (DiscoverTape.output plan).length)]

def main (args : List String) : IO UInt32 := do
  let app :: left :: right :: first :: second :: pre :: bl :: br :: bd :: bt ::
      log :: trace :: root :: scenario :: order :: earlier :: pid :: status :: ev := args
    | IO.eprintln "usage: DiscoverInspect APP LEFT RIGHT FIRST SECOND PRE BL BR BD BT LOG TRACE ROOT CASE ORDER PRELOAD PID STATUS EVENTS..."
      return 2
  try
    unless order == "early" || order == "late" do
      throw (IO.userError "invalid directory order")
    let h : AliasFiles.Host := ⟨(← IO.FS.readBinFile app).data,← file left,← file right⟩
    let s := OwnerPath.two need (← candidate first) (← candidate second)
    let b : OwnerPlacement.Bases := ⟨⟨← num bl,← num br,← num bd⟩,← num bt⟩
    let ctx : Context := ⟨root,scenario,order == "late",earlier,← num pid⟩
    let e : Evidence := ⟨(← IO.FS.readBinFile log).data,← IO.FS.readFile trace,← num status,ev⟩
    let some ans := inspect ctx h s (← candidate pre) b e
      | IO.eprintln "receipt rejected"
        return (1 : UInt32)
    IO.println ans.compress
    return 0
  catch err =>
    IO.eprintln err
    return 2
