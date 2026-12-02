import AbiLean.ConditionalExplicit

open AbiLean.ConditionalExplicit

def main : IO Unit := do
  for row in canonical do
    IO.println s!"{row.conversion.toNat},{row.oldExplicit.toNat},{row.newExplicit.toNat},{row.implicitClient.toNat}"
