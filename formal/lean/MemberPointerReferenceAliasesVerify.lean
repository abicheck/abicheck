import Lean
import AbiLean.MemberPointerReferenceAliases

open Lean
open AbiLean.MemberPointerReferenceAliases

def observationJson (useMember : Bool) (row : Scenario) : Json :=
  let (before, after, changed, client) := observe useMember row
  let findings := (List.zip names (List.zip before after)).filter
    (fun (name, _, _) => name ∈ changed)
  let ordered := findings.mergeSort (fun a b => a.1 <= b.1)
  let verdict := if changed.isEmpty then "NO_CHANGE" else "BREAKING"
  Json.arr #[toJson (ordered.map fun (name, old, new) => [name, old, new]),
    toJson verdict, toJson client]

def verify (receipt : Json) : Except String Unit := do
  let standard ← receipt.getObjValAs? String "standard"
  unless standard ∈ ["c++17", "c++20", "c++23"] do
    throw s!"unsupported replay standard {standard}"
  let releaseCount ← receipt.getObjValAs? Nat "compiled_releases"
  let scenarioCount ← receipt.getObjValAs? Nat "executed_scenarios"
  unless (releaseCount, scenarioCount) ∈ [(12, reference.length), (4, compact.length)] do
    throw "unexpected release or scenario count"
  let rows ← receipt.getObjVal? "compact_rows"
  let expected := Json.arr ((compact.map (observationJson (standard != "c++17"))).toArray)
  unless rows == expected do
    throw "replay differs from the Lean observation"

def main (paths : List String) : IO Unit := do
  if paths.isEmpty then
    throw (IO.userError "provide at least one AbiForge replay receipt")
  for path in paths do
    let contents ← IO.FS.readFile path
    match Json.parse contents >>= verify with
    | .ok _ => IO.println s!"{path}: observation matches"
    | .error message => throw (IO.userError s!"{path}: {message}")
