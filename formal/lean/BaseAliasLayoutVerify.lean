import Lean
import AbiLean.BaseAliasLayout

open Lean
open AbiLean.BaseAliasLayout
open AbiLean.MemberMethodPointerQualifierAliases (State)

private def stateJson (state : State) : Json :=
  Json.arr #[toJson state.1, toJson state.2]

private def rowJson (row : Scenario) : Json :=
  let ((old, new), (kinds, client)) := observe row
  Json.arr #[stateJson old, stateJson new, toJson kinds, toJson client]

private def verify (receipt : Json) : Except String Unit := do
  let releases ← receipt.getObjValAs? Nat "compiled_releases"
  let comparisons ← receipt.getObjValAs? Nat "executed_scenarios"
  unless (releases, comparisons) ∈ [(12, reference.length), (4, compact.length)] do
    throw "unexpected base alias release or comparison count"
  let rows ← receipt.getObjVal? "compact_rows"
  unless rows == Json.arr ((compact.map rowJson).toArray) do
    throw "base alias replay differs from the Lean observation"

def main (paths : List String) : IO Unit := do
  if paths.isEmpty then
    throw (IO.userError "provide at least one AbiForge base alias layout receipt")
  for path in paths do
    let contents ← IO.FS.readFile path
    match Json.parse contents >>= verify with
    | .ok _ => IO.println s!"{path}: observation matches"
    | .error message => throw (IO.userError s!"{path}: {message}")
