import AbiLean.NamedUnicode

open AbiLean.NamedUnicode

def main : IO Unit := do
  for (old, new, client) in canonical do
    let (_, _, before, after) := observe (old, new, client)
    IO.println s!"{old.1.val},{new.1.val},{client.val},{before.toNat},{after.toNat}"
