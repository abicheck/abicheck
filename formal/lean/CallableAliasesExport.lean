import AbiLean.CallableAliases

open AbiLean.CallableAliases

def main : IO Unit := do
  for (old, new) in canonical do
    IO.println s!"{old.val},{new.val}"
