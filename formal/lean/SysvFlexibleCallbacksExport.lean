import AbiLean.SysvFlexibleCallbacks

open AbiLean.SysvFlexibleCallbacks

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun f => IO.println (csvRow f)); return 0
  | ["basis"] => basis.forM (fun f => IO.println (csvRow f)); return 0
  | _ => return 1
