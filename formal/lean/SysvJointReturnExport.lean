import AbiLean.SysvBoundary

open AbiLean.SysvBoundary.JointReturn

def main (args : List String) : IO Unit := do
  for i in List.finRange 2048 do
    let (old, new) := row (args == ["partial"]) i
    match report s!"entry_{i.val}" old new with
    | (true, some (kind, sym, before, after, text)) =>
      IO.println (String.intercalate "\t" [toString i.val, kind, sym, before, after, text])
    | _ => IO.println i.val
