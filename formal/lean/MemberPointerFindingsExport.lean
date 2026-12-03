import AbiLean.ReflectedMemberPointers

open AbiLean.ReflectedMemberPointers

def main : IO Unit := do
  for row in findingSchedule do
    let ((a, b), (c, d)) := selectedTypes row
    IO.println s!"{if a then 1 else 0},{if b then 1 else 0},{if c then 1 else 0},{if d then 1 else 0}"
