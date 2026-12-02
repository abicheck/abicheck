import AbiLean.LambdaConstObject

open AbiLean.LambdaConstObject

def main : IO Unit := do
  for (old, new, _, _, client) in canonical do
    IO.println s!"{old.val},{new.val},{client.val}"
