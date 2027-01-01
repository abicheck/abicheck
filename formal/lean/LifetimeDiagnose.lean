/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeDiagnose
import Lean.Data.Json

/-! Print every ordered pair of probes at a common address, including ties. -/
open AbiLean.LifetimeLog
open AbiLean.LifetimeEvidence (fill)
open AbiLean.LifetimeChange (Cause)
open AbiLean.LifetimeDiagnose (diagnose scan)
open AbiLean.LifetimeVM (run initial)
open Lean (Json toJson)

private def label : Cause → String
  | .fill => "fill"
  | .replace => "replace"
  | .unmap => "unmap"
  | .fileWrite => "fileWrite"
  | .privateStore => "privateStore"

def main (args : List String) : IO UInt32 := do
  let [old,other,path] := args
    | IO.eprintln "usage: LifetimeDiagnose OLD_SO NEW_SO LOG"
      return 2
  let fs := pair (← IO.FS.readBinFile old).data (← IO.FS.readBinFile other).data
  let raw ← IO.FS.readFile path
  let some rows := parse raw
    | IO.eprintln "receipt rejected"
      return 1
  let some _ := check fs rows
    | IO.eprintln "receipt rejected"
      return 1
  let xs := operations rows
  let v := fill (measure fs rows) 0
  let reads := xs.enum.filterMap fun (i,op) => match op with
    | .read a => some (i,a)
    | _ => none
  let mut result := #[]
  for (i,x) in reads do
    for (j,y) in reads do
      if i < j && x == y then
        let some s := run (lengths fs) v (initial v) (xs.take i)
          | return 1
        let segment := (xs.drop i).take (j+1-i)
        let ans := diagnose (lengths fs) v x s segment
        let (idx,what) := match ans with
          | none => (Json.null,if (scan (lengths fs) v x s segment).isSome then "restored" else "stable")
          | some (p,k) => (toJson (i+p),label k)
        result := result.push (Json.arr #[toJson i,toJson j,idx,toJson what])
  IO.println (Json.arr result).compress
  return 0
