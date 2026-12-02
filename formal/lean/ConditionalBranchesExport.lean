import AbiLean.ConditionalBranches

open AbiLean.ConditionalBranches

def main : IO Unit := do
  for old in [false, true] do
    for new in [false, true] do
      for row in List.range 4 do
        let a := row.testBit 1
        let b := row.testBit 0
        IO.println s!"{old.toNat},{new.toNat},{a.toNat},{b.toNat},{arm old a b},{arm new a b},{(selected.testBit row).toNat}"
