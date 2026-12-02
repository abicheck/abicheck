import AbiLean.FloatingUserLiteral

open AbiLean.FloatingUserLiteral

def main : IO Unit := do
  for row in canonical do
    let (old, new, client) := row
    IO.println s!"{value old.1},{value new.1},{value client}"
