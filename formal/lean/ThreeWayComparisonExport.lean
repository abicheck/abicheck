import AbiLean.ThreeWayComparison

open AbiLean.ThreeWayComparison

def main : IO Unit := do
  for row in canonical do
    let (old, new, _, _, client) := row
    IO.println s!"{old.toNat},{new.toNat},{client.val}"
