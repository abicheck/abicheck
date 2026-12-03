import AbiLean.ThreeCallableLevels

open AbiLean.ThreeCallableLevels

def encodeState (state : State) : String :=
  s!"{state.1.1.toNat},{state.1.2.1.toNat},{state.1.2.2.toNat},{state.2.toNat}"

def main : IO Unit := do
  for (old, new) in canonical do
    IO.println s!"{encodeState old},{encodeState new}"
