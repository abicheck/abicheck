import AbiLean.UsingEnumRetarget

open AbiLean.UsingEnumRetarget

def main : IO Unit := do
  for row in canonical do
    let (name, oldOwner, newOwner) := row.key
    IO.println s!"{name.toNat},{oldOwner.toNat},{newOwner.toNat}"
