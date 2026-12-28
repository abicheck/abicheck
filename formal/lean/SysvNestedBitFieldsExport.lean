import AbiLean.SysvNestedBitFields

open AbiLean.SysvNestedBitFields

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun (name, items) => IO.println (csvRow name items)); return 0
  | ["basis"] => basis.forM (fun (name, items) => IO.println (csvRow name items)); return 0
  | ["result-basis"] => resultBasis.forM (fun (name, items) => IO.println (csvRow name items)); return 0
  | _ => return 1
