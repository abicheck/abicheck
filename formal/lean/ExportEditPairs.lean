import AbiLean.EditPairs

open AbiLean.EditPairs

def main : IO Unit := do
  let ops : List (String × Op) := [("swap", .swap), ("pack", .pack), ("widen", .widen), ("insert", .insert)]
  let showRow := fun (name : String) (s : State) =>
    IO.println s!"{name},{offset s .a},{offset s .b},{stride s},{alignment s}"
  showRow "base" base
  for (n, a) in ops do
    showRow n (act a base)
    for (m,b) in ops do
      if a != .insert || b != .insert then
        showRow (n ++ "+" ++ m) ((AbiLean.Assurance.compose (edit a) (edit b)).run base)
