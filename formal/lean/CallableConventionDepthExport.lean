import AbiLean.CallableConventionDepth

open AbiLean.CallableConventionDepth

def encodeDepth (state : FourLevels.State) : String :=
  let (levels, named) := state
  let ((outer, upper, lower), leaf) := levels
  s!"{outer.toNat},{upper.toNat},{lower.toNat},{leaf.toNat},{named.toNat}"

def encodeConvention (state : Conventions.State) : String :=
  s!"{state.1.val},{state.2.1.toNat},{state.2.2.toNat}"

def main (args : List String) : IO Unit := do
  match args with
  | ["depth"] =>
    for (old, new) in FourLevels.canonical do
      IO.println s!"{encodeDepth old},{encodeDepth new}"
  | ["convention"] =>
    for (old, new) in Conventions.canonical do
      IO.println s!"{encodeConvention old},{encodeConvention new}"
  | _ => throw (IO.userError "expected depth or convention")
