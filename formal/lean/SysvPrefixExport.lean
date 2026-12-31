import AbiLean.SysvCxxInvisibleCall

open AbiLean.SysvCxxInvisibleCall
open AbiLean.SysvCxxInvisibleCall.TraitPair

def main : IO Unit := do
  for (g, f) in pressures do
    let sym := s!"prefix_{g}_{f}"
    let i := (scalarPrefix g f).length
    for (name, route) in [("debug", Route.debug), ("declaration", Route.declaration),
                           ("missing", Route.missing)] do
      let (l, r) := sample route
      let columns := [toString g, toString f, name, sym]
      match report sym sym i (entry false false) (entry false false) false true l r with
      | (true, some (kind, _, x, y, text)) =>
        IO.println (String.intercalate "\t" (columns ++ [kind, x, y, text]))
      | _ => IO.println (String.intercalate "\t" columns)
