import AbiLean.SysvBoundary

open AbiLean.SysvBoundary.JointReturn

def main : IO Unit := do
  for i in List.finRange 1024 do
    match report s!"entry_{i.val}" (sample 0) (sample i) with
    | (true, some (kind, sym, before, after, text)) =>
      IO.println (String.intercalate "\t" [toString i.val, kind, sym, before, after, text])
    | _ => IO.println i.val
