import AbiLean.UsingEnum

open AbiLean.UsingEnum

def main : IO Unit := do
  for (old, new, busy) in canonical do
    IO.println s!"{old.val},{new.val},{busy.toNat}"
