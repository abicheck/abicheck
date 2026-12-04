import AbiLean.PackIndexArrayReturns

open AbiLean.PackIndexArrayReturns

def main : IO Unit := do
  for row in compact do
    let ((oldType, oldBound), (newType, newBound)) := observed row
    IO.println s!"{oldType.toNat},{oldBound.toNat},{newType.toNat},{newBound.toNat}"
