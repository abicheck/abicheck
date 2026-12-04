import Lean
import AbiLean.MemberPointerQualifierAliases

open Lean
open AbiLean.MemberPointerQualifierAliases

def observationJson (arrayMember : Bool) (row : Scenario) : Json :=
  let obs := observe arrayMember row
  Json.arr #[toJson obs.before, toJson obs.after, toJson obs.verdict, toJson obs.findings,
    toJson obs.typedClientAccepts, toJson obs.directClientAccepts, toJson obs.frozenClient]

def verify (receipt : Json) : Except String Unit := do
  let standard ← receipt.getObjValAs? String "standard"
  unless standard ∈ ["c++17", "c++20", "c++23"] do
    throw s!"unsupported replay standard {standard}"
  let releases ← receipt.getObjValAs? Nat "compiled_releases"
  let comparisons ← receipt.getObjValAs? Nat "executed_scenarios"
  let arrayMember ← match receipt.getObjVal? "array_member" with
    | .ok json => fromJson? (α := Bool) json
    | .error _ => pure false
  unless (releases, comparisons) ∈ [(6, reference.length), (2, compact.length)] do
    throw "unexpected release or comparison count"
  let rows ← receipt.getObjVal? "compact_rows"
  unless rows == Json.arr ((compact.map (observationJson arrayMember)).toArray) do
    throw "qualifier replay differs from the Lean observation"

def main (paths : List String) : IO Unit := do
  if paths.isEmpty then
    throw (IO.userError "provide at least one AbiForge qualifier replay receipt")
  for path in paths do
    let contents ← IO.FS.readFile path
    match Json.parse contents >>= verify with
    | .ok _ => IO.println s!"{path}: observation matches"
    | .error message => throw (IO.userError s!"{path}: {message}")
