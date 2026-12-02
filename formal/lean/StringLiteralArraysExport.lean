import AbiLean.StringLiteralArrays

open AbiLean.StringLiteralArrays

def main : IO Unit := do
  for row in canonical do
    IO.println s!"{row.1.1.val},{row.2.1.val}"
