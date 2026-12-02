import AbiLean.ModulePartitions

open AbiLean.ModulePartitions

def main : IO Unit := do
  for row in canonical do
    let ((a, b), (c, d)) := observe row
    IO.println s!"{if a then 1 else 0},{if b then 1 else 0},{if c then 1 else 0},{if d then 1 else 0}"
