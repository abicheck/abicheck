import AbiLean.LambdaConstraints

open AbiLean.LambdaConstraints

def main : IO Unit := do
  for (old, new, _, _, client) in canonical do
    IO.println s!"{old.val},{new.val},{client.val}"
