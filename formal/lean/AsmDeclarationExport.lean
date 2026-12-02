import AbiLean.AsmDeclaration

open AbiLean.AsmDeclaration

def main : IO Unit := do
  for row in canonical do
    let (before, after) := observe row
    IO.println s!"{before},{after}"
