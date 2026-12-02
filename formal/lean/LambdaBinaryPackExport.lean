import AbiLean.LambdaBinaryPack

open AbiLean.LambdaBinaryPack

def main : IO Unit := do
  for (old, new, _, _, client) in canonical do
    IO.println s!"{old.val},{new.val},{client.val}"
