import AbiLean.OverloadUpgrade

open AbiLean.ConstraintOverload

def main : IO Unit := do
  for row in List.range 12 do
    let release := row / 4
    let size := extent (row % 4)
    IO.println s!"{release},{size},{result 0 size},{result release size},{((selected release).testBit (row % 4)).toNat}"
