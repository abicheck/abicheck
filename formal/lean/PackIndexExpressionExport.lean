import AbiLean.PackIndexExpression

open AbiLean.PackIndexExpression

def main : IO Unit := do
  for row in canonical do
    IO.println s!"{row.repeated.toNat},{row.oldIndex.toNat},{row.newIndex.toNat}"
