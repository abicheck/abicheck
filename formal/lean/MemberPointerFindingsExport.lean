import AbiLean.ReflectedMemberPointers

open AbiLean.ReflectedMemberPointers

def main (args : List String) : IO Unit := do
  let schedule ← match args with
    | [] => pure findingSchedule
    | ["isolated"] => pure isolatedSchedule
    | _ => throw (IO.userError "expected no arguments or isolated")
  for row in schedule do
    let ((a, b), (c, d)) := selectedTypes row
    IO.println s!"{if a then 1 else 0},{if b then 1 else 0},{if c then 1 else 0},{if d then 1 else 0}"
