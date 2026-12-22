import AbiLean.ClangRoutes

open AbiLean.ClangRoutes

def main : IO Unit := do
  IO.println "mode,old,new,refused,representative_old,representative_new"
  for (m, label) in [(Mode.plain,"plain"), (.group,"group"), (.distinct,"distinct")] do
    for a in List.finRange 4 do
      for b in List.finRange 4 do
        let p := representative m (a,b)
        IO.println s!"{label},{a},{b},{refused m (a,b)},{p.1},{p.2}"
