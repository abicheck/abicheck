import AbiLean.PackIndexing

open AbiLean.PackIndexing

def main : IO Unit := do
  for (shape, oldIndex, newIndex) in keys do
    IO.println s!"{shape.val},{oldIndex.toNat},{newIndex.toNat}"
