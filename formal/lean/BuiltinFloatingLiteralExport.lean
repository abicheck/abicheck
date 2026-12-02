import AbiLean.BuiltinFloatingLiteral

open AbiLean.BuiltinFloatingLiteral

private def emit (n : Nat) : IO Unit := do
  for row in canonical n do
    let (old, new) := observe row
    IO.println s!"{n},{old.val},{new.val}"

def main : IO Unit := do
  emit 4
  emit 6
