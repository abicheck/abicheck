import AbiLean.LambdaStatic

open AbiLean.LambdaStatic

def main : IO Unit := do
  for (old, new, _, _, client) in canonical do
    IO.println s!"{old.toNat},{new.toNat},{client.val}"
