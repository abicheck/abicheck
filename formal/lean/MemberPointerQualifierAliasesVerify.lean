import Lean
import AbiLean.MemberMethodPointerQualifierAliases

open Lean
open AbiLean.MemberPointerQualifierAliases

def observationJson (obs : Observation) : Json :=
  Json.arr #[toJson obs.before, toJson obs.after, toJson obs.verdict, toJson obs.findings,
    toJson obs.typedClientAccepts, toJson obs.directClientAccepts, toJson obs.frozenClient]

def optionalBool (receipt : Json) (name : String) : Except String Bool :=
  match receipt.getObjVal? name with
  | .ok json => fromJson? json
  | .error _ => pure false

def verify (receipt : Json) : Except String Unit := do
  let standard ← receipt.getObjValAs? String "standard"
  unless standard ∈ ["c++17", "c++20", "c++23"] do
    throw s!"unsupported replay standard {standard}"
  let releases ← receipt.getObjValAs? Nat "compiled_releases"
  let comparisons ← receipt.getObjValAs? Nat "executed_scenarios"
  let arrayMember ← optionalBool receipt "array_member"
  let methodMember ← optionalBool receipt "method_member"
  if arrayMember && methodMember then
    throw "expected a single member shape"
  let (counts, observations) :=
    if methodMember then
      let reference := AbiLean.MemberMethodPointerQualifierAliases.reference
      let compact := AbiLean.MemberMethodPointerQualifierAliases.compact
      ([(12, reference.length), (4, compact.length)],
        compact.map AbiLean.MemberMethodPointerQualifierAliases.observe)
    else
      ([(6, reference.length), (2, compact.length)], compact.map (observe arrayMember))
  unless (releases, comparisons) ∈ counts do
    throw "unexpected release or comparison count"
  let rows ← receipt.getObjVal? "compact_rows"
  unless rows == Json.arr ((observations.map observationJson).toArray) do
    throw "qualifier replay differs from the Lean observation"

def main (paths : List String) : IO Unit := do
  if paths.isEmpty then
    throw (IO.userError "provide at least one AbiForge qualifier replay receipt")
  for path in paths do
    let contents ← IO.FS.readFile path
    match Json.parse contents >>= verify with
    | .ok _ => IO.println s!"{path}: observation matches"
    | .error message => throw (IO.userError s!"{path}: {message}")
