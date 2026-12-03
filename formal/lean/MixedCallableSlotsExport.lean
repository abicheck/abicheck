import AbiLean.MixedCallableSlots

open AbiLean.MixedCallableSlots

def main : IO Unit := do
  for ((oldType, oldNamed), (newType, newNamed)) in canonical do
    IO.println s!"{oldType.val},{oldNamed.toNat},{newType.val},{newNamed.toNat}"
