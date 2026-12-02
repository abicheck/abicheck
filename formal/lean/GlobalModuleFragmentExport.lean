import AbiLean.GlobalModuleFragment

open AbiLean.GlobalModuleFragment

def writeRows (view : String) (rows : List Row) : IO Unit := do
  for row in rows do
    let ((a, b), (c, d)) := joint row
    IO.println s!"{view},{if a then 1 else 0},{if b then 1 else 0},{if c then 1 else 0},{if d then 1 else 0}"

def main : IO Unit := do
  writeRows "visibility" visibilitySchedule
  writeRows "joint" jointSchedule
