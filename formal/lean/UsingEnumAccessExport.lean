import AbiLean.UsingEnumAccess

open AbiLean.UsingEnumAccess

def main : IO Unit := do
  for (old, new, derived) in canonical do
    IO.println s!"{old.val},{new.val},{derived.toNat}"
