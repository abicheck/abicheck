import AbiLean.CoroutineBodies

open AbiLean.CoroutineBodies

def main : IO Unit := do
  for old in [false, true] do
    for new in [false, true] do
      for input in List.range 3 do
        IO.println s!"{old.toNat},{new.toNat},{input},{result old input},{result new input},{((selected old new).testBit input).toNat}"
