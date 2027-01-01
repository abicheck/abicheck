/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeLog
import Lean.Data.Json

/-! Replay archived files as byte arrays. Never follow a path from the log. -/
open AbiLean.LifetimeLog
open Lean (Json toJson)

def main (args : List String) : IO UInt32 := do
  let [old,other,path] := args
    | IO.eprintln "usage: LifetimeInspect OLD_SO NEW_SO LOG"
      return 2
  let fs := pair (← IO.FS.readBinFile old).data (← IO.FS.readBinFile other).data
  let raw ← IO.FS.readFile path
  let some rows := parse raw
    | IO.eprintln "receipt rejected"
      return 1
  let some xs := check fs rows
    | IO.eprintln "receipt rejected"
      return 1
  IO.println (Json.mkObj [("events",toJson rows.length),("observations",toJson xs.length),
    ("sources",toJson (xs.map name))]).compress
  return 0
