import AbiLean.CallableAliasChains

open AbiLean.CallableAliasChains

def main : IO Unit := do
  for ((old, oldForm, oldLink), (new, newForm, newLink)) in canonical do
    IO.println s!"{old.toNat},{oldForm.toNat},{oldLink.toNat},{new.toNat},{newForm.toNat},{newLink.toNat}"
