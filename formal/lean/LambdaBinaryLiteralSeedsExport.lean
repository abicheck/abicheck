import AbiLean.LambdaBinaryLiteralSeeds

open AbiLean.LambdaBinaryLiteralSeeds

def main : IO Unit := do
  for (old, new, client) in canonical do
    let (before, after) := outcome old new client
    IO.println s!"{old.val},{new.val},{client.val},{before.toNat},{after.toNat}"
