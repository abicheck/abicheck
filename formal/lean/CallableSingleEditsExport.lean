import AbiLean.CallableSingleEdits

open AbiLean.CallableSingleEdits

def main : IO Unit := do
  for depth in [5, 8] do
    for (key, oldNamed, newNamed) in canonical depth do
      let edit := match key with
        | none => "-1,0"
        | some (level, reverse) => s!"{level.val},{reverse.toNat}"
      IO.println s!"{depth},{edit},{oldNamed.toNat},{newNamed.toNat}"
