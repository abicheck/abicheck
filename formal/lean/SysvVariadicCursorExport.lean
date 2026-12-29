import AbiLean.SysvVariadicCursor

open AbiLean.SysvVariadicCursor

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun (s, p) => IO.println (csvRow s p)); return 0
  | ["basis"] => basis.forM (fun (s, p) => IO.println (csvRow s p)); return 0
  | _ => return 1
