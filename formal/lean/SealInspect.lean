/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealNames
import AbiLean.SealCount
import AbiLean.SealAtlas
import Lean.Data.Json

/-! Replay a numerical syscall projection and normalized diagnostic tokens.
Only the bytes of the supplied files are read. The adapter supplies names, the
process prefix and numerical system call results. The debugger address is unobserved. -/
open AbiLean
open Lean (Json toJson)

private def file (path : String) : IO RelayFiles.File := do
  let some name := (System.FilePath.mk path).fileName
    | throw (IO.userError s!"expected file path, received {path}")
  return (name.toUTF8.data.toList,(← IO.FS.readBinFile path).data)

private def candidate (path : String) : IO (Option RelayFiles.File) := do
  if path = "-" then return none
  return some (← file path)

private def num (s : String) : IO Nat := do
  let some n := s.toNat? | throw (IO.userError s!"expected a natural number, received {s}")
  return n

private def syscall (s : String) : IO SealOffsets.Op := do
  match s.splitOn ":" with
  | [n] => return .inl (← num n)
  | [a,n] => return .inr (← num a,← num n)
  | _ => throw (IO.userError "invalid operation")

private def view : AliasModel.Event → Option (String × List Nat)
  | .dependency => some ("dependency",[])
  | .version => some ("version",[])
  | .missingPeer => some ("missingPeer",[])
  | .missingSlot => some ("missingSlot",[])
  | .returned a z _ => some ("ready",[a,z])
  | _ => none

private def report (host : AliasFiles.Host) (first second pre : Option RelayFiles.File)
    (b : OwnerPlacement.Bases) (names : SealText.Names) (raw : Array UInt8) (ops : List SealOffsets.Op)
    (ev : List String) (exit : Nat) : Option Json := do
  let k ← OwnerModel.demand host
  let s := OwnerPath.two k.need first second
  let (calls,r) ← SealNames.verify host s pre b 0 names raw ops ev exit
  let i ← SealDomain.parse host s pre b 0
  let (stop,values) ← view r.event
  let bs := SealScript.script b i
  let orders := SealCount.histories b i
  guard (orders.all fun ps => SealOrder.check bs ps &&
    SealAccess.check (SealScript.lock b) (SealOrder.weave bs ps))
  guard (SealAtlas.decode (SealScript.marks b i) == some (SealAtlas.classify i))
  let sizes := (bs.flatMap SealOrder.Block.stores).length
  return Json.mkObj [("calls",toJson (calls.map fun c => [c.1,c.2.1,c.2.2])),
    ("values",toJson values),("stop",toJson stop),("stores",toJson sizes),
    ("histories",toJson orders.length)]

def main (args : List String) : IO UInt32 := do
  let app :: left :: right :: first :: second :: pre :: bl :: br :: bd :: bt ::
      log :: stamp :: appName :: aName :: bName :: mainName :: extraName :: ops :: status :: ev := args
    | IO.eprintln "usage: SealInspect APP LEFT RIGHT FIRST SECOND PRE BL BR BD BT LOG STAMP APP_PATH LEFT_PATH RIGHT_PATH OWNER_PATH EXTRA_PATH OPS STATUS EVENTS..."
      return 2
  try
    let h : AliasFiles.Host := ⟨(← IO.FS.readBinFile app).data,← file left,← file right⟩
    let b : OwnerPlacement.Bases := ⟨⟨← num bl,← num br,← num bd⟩,← num bt⟩
    let names : SealText.Names := ⟨stamp,fun
      | .app => appName | .left => aName | .right => bName
      | .owner => mainName | .extra => extraName⟩
    let some ans := report h (← candidate first) (← candidate second) (← candidate pre)
        b names (← IO.FS.readBinFile log).data (← (ops.splitOn ",").mapM syscall) ev (← num status)
      | IO.eprintln "receipt rejected"
        return (1 : UInt32)
    IO.println ans.compress
    return 0
  catch e =>
    IO.eprintln e
    return 2
