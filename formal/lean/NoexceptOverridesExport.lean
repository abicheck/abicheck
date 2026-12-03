import AbiLean.NoexceptOverrides

open AbiLean.NoexceptOverrides

def main : IO Unit := do
  for (profile, old, new) in canonical do
    IO.println s!"{profile.val},{if old.1 then 1 else 0},{if new.1 then 1 else 0}"
