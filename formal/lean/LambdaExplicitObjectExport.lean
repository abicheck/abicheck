import AbiLean.LambdaExplicitObject

open AbiLean.LambdaExplicitObject

def main : IO Unit := do
  for (old, new, _, _, client) in canonical do
    IO.println s!"{old.val},{new.val},{client.val}"
