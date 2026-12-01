import AbiLean.OverloadUpgrade
open AbiLean.OverloadUpgrade

def main : IO Unit := do
  for r in List.range 6 do
    let edit := #["identity", "add-int", "add-unsigned"][r/2]!
    let arg := #["int", "long"][r%2]!
    IO.println s!"{edit},{arg},{result (r/2) (r%2)},{(selected.testBit r).toNat}"
