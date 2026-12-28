import AbiLean.SysvX87Transport

open AbiLean.SysvX87Transport

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun f => IO.println (csvRow f)); return 0
  | ["basis"] => basis.forM (fun f => IO.println (csvRow f)); return 0
  | _ => return 1
