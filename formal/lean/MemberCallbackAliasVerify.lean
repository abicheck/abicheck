import Lean
import AbiLean.NestedCallableAliases

open Lean
open AbiLean.NestedCallableAliases

def stateJson (state : State) : Json :=
  toJson [state.1.toNat, state.2.1.toNat, state.2.2.toNat]

def observationRows (schedule : List Row) : List Json :=
  ["using", "typedef"].flatMap fun form =>
    [false, true].flatMap fun qualified =>
      ((List.range schedule.length).zip schedule).map fun (index, row) =>
        let (old, new, finding) := observeMemberCallback qualified row
        Json.mkObj [
          ("alias", toJson s!"Alias_{form}_{qualified.toNat}_{index}"),
          ("form", toJson form), ("qualified_pointer", toJson qualified),
          ("old", stateJson row.1), ("new", stateJson row.2),
          ("old_type", toJson old), ("new_type", toJson new), ("finding", toJson finding)]

def verify (receipt : Json) : Except String Unit := do
  let edition ← receipt.getObjValAs? String "edition"
  unless edition ∈ ["c++17", "c++20", "c++23"] do
    throw s!"unsupported replay standard {edition}"
  let size ← receipt.getObjValAs? Nat "scheduled_pairs_per_profile"
  let schedule ← match size with
    | 16 => pure canonical
    | 64 => pure reference
    | _ => throw s!"unsupported replay schedule size {size}"
  let rows ← receipt.getObjVal? "rows"
  unless rows == Json.arr (observationRows schedule).toArray do
    throw "member callback alias replay differs from the Lean observation"

def main (paths : List String) : IO Unit := do
  if paths.isEmpty then
    throw (IO.userError "provide at least one member callback alias replay receipt")
  for path in paths do
    let contents ← IO.FS.readFile path
    match Json.parse contents >>= verify with
    | .ok _ => IO.println s!"{path}: observation matches"
    | .error error => throw (IO.userError s!"{path}: {error}")
