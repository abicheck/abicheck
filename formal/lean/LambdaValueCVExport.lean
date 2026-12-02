import AbiLean.LambdaValueCV

open AbiLean.LambdaValueCV

def main : IO Unit := do
  for (old, new, _, _) in pointerSchedule do
    IO.println s!"pointer,{old.val},{new.val}"
  for (old, new, _, _) in bodySchedule do
    IO.println s!"body,{old.val},{new.val}"
