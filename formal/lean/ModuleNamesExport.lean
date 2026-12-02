import AbiLean.ModuleNames

open AbiLean.ModuleNames

def main : IO Unit := do
  for row in canonical do
    let ((a, b), (c, d)) := observe row
    IO.println s!"{a},{if b then 1 else 0},{c},{if d then 1 else 0}"
