import AbiLean.ContractAssertions

open AbiLean.ContractAssertions

def main : IO Unit := do
  for row in canonical do
    let ((a, b, c), (d, e, f)) := observe row
    IO.println s!"{a.toNat},{b.toNat},{c.toNat},{d.toNat},{e.toNat},{f.toNat}"
