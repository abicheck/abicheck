import AbiLean.ComparisonFamilies

open AbiLean.ComparisonFamilies.Origins

def main : IO Unit := do
  for (((a, b), x), ((c, d), y), equality, _) in canonical do
    IO.println s!"{a.toNat},{b.toNat},{x.toNat},{c.toNat},{d.toNat},{y.toNat},{equality.toNat}"
