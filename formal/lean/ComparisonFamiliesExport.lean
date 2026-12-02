import AbiLean.ComparisonFamilies

open AbiLean.ComparisonFamilies

def main : IO Unit := do
  for ((a, b), (c, d), equality, _) in canonical do
    IO.println s!"{a.toNat},{b.toNat},{c.toNat},{d.toNat},{equality.toNat}"
