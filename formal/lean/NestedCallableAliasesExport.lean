import AbiLean.NestedCallableAliases

open AbiLean.NestedCallableAliases

def main : IO Unit := do
  for ((oldOuter, oldInner, oldNamed), (newOuter, newInner, newNamed)) in canonical do
    IO.println s!"{oldOuter.toNat},{oldInner.toNat},{oldNamed.toNat},{newOuter.toNat},{newInner.toNat},{newNamed.toNat}"
