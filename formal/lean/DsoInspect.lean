/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoProjection
import AbiLean.DsoImages

/-! Compare file contents to the compiled fixtures, then check the files
independently of that comparison. The provider basename is the lookup name. -/
open AbiLean DsoProjection

private def providers : List (String × List UInt8) :=
  [("old", DsoImages.old), ("changed", DsoImages.changed), ("moved", DsoImages.moved),
   ("wrongVersion", DsoImages.wrongVersion), ("missing", DsoImages.missing)]

private def describe : Outcome → String
  | .absent => "absent"
  | .version => "version mismatch"
  | .symbol => "symbol missing"
  | .returned slot o =>
    s!"returned PLT={o.plt} GOT={slot} st_value={o.leaf.target} offset={o.leaf.off} " ++
    s!"EAX={o.leaf.value} exit={o.leaf.value % 256}"

def main (paths : List String) : IO UInt32 := do
  let clientPath :: first :: rest := paths
    | IO.eprintln "usage: lake env lean --run DsoInspect.lean CLIENT LIBRARY ..."
      return 2
  let client := (← IO.FS.readBinFile clientPath).data.toList
  let identity := if client == DsoImages.client then "client" else "unlisted"
  IO.println s!"{clientPath} fixture={identity}"
  let mut status : UInt32 := 0
  for path in first :: rest do
    let some name := (System.FilePath.mk path).fileName
      | IO.eprintln s!"{path} has no basename"
        return 2
    let bytes := (← IO.FS.readBinFile path).data.toList
    let fixture := ((providers.find? fun p => p.2 == bytes).map Prod.fst).getD "unlisted"
    match inspect client name.toUTF8.data.toList bytes with
    | none =>
      IO.eprintln s!"{path} fixture={fixture} outside the supported fragment"
      status := 1
    | some result => IO.println s!"{path} fixture={fixture} {describe result}"
  return status
