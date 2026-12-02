import AbiLean.CharacterLiteralValues

open AbiLean.CharacterLiteralValues

def main : IO Unit := do
  for row in canonical do
    let (before, after) := observe row
    IO.println s!"{before},{after}"
