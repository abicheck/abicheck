import AbiLean.FoldExpandedSubsumption

open AbiLean.FoldExpandedSubsumption

def main : IO Unit := do
  for expanded in [false, true] do
    for (old, new, client) in canonical false false expanded do
      let (before, after) := outcome false expanded old new client
      IO.println s!"{expanded.toNat},{old.val},{new.val},{client.val},{before.val},{after.val}"
