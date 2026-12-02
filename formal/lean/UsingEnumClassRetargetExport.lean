import AbiLean.UsingEnumClassRetarget

open AbiLean.UsingEnumClassRetarget

def main : IO Unit := do
  for row in canonical do
    let (oldAccess, newAccess, name, oldOwner, newOwner) := observed row
    IO.println s!"{oldAccess.toNat},{newAccess.toNat},{name.toNat},{oldOwner.toNat},{newOwner.toNat}"
