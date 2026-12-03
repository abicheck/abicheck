import AbiLean.CallbackNoexcept

def main : IO Unit := do
  for (old, new) in AbiLean.CallbackNoexcept.canonical do
    IO.println s!"{if old.1 then 1 else 0},{if new.1 then 1 else 0}"
