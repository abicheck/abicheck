import AbiLean.Labels

open AbiLean.Labels

def main : IO Unit := do
  for row in canonical do
    let ((a, b), (c, d)) := observe row
    IO.println s!"{a},{b},{c},{d}"
