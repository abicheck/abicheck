/- SPDX-License-Identifier: Apache-2.0 -/
import OriginMatrix
import Lean.Data.Json

/-! Compare archived, grouped address-free views with the proved catalog. -/
open Lean (Json)
open AbiLean.OriginMatrix (Row check)

private def view (v : Json) : Except String Row := do
  let d : Nat ← v.getObjValAs? Nat "winner"
  return (some d,← v.getObjValAs? Bool "preload",← v.getObjValAs? (List String) "marks")

def main (files : List String) : IO Unit := do
  if files.isEmpty then throw (IO.userError "expected compiler JSON files")
  for path in files do
    let j ← IO.ofExcept (Json.parse (← IO.FS.readFile path))
    for lang in ["c17","c++17"] do
      let block ← IO.ofExcept (j.getObjVal? lang)
      let entries ← IO.ofExcept (block.getObjValAs? (List Json) "views")
      let rows ← IO.ofExcept (entries.mapM view)
      unless check rows do throw (IO.userError s!"inexact coverage in {path} {lang}")
      IO.println s!"{path} {lang} matches all 24 modeled views"
