import AbiLean.CallableSiblingIndirections

open AbiLean.CallableSiblingIndirections

def main : IO Unit := do
  for ((oldSibling, oldCallback, oldNamed), (newSibling, newCallback, newNamed)) in erasedCanonical do
    IO.println s!"{oldSibling.toNat},{oldCallback.toNat},{oldNamed.toNat},{newSibling.toNat},{newCallback.toNat},{newNamed.toNat}"
