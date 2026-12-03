import AbiLean.StructuredBindings

open AbiLean.StructuredBindings

def main : IO Unit := do
  for row in reportSchedule do
    let ((a, b), (c, d)) := observe row
    IO.println s!"{a - 1},{b - 3},{c - 1},{d - 3}"
