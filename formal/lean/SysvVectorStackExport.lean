import AbiLean.SysvVectorStack

open AbiLean.SysvVectorStack

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun f => IO.println (row f)); return 0
  | ["basis"] => basis.forM (fun f => IO.println (row f)); return 0
  | ["mixed"] => fixtures.forM (fun f => IO.println (mixedRow f)); return 0
  | _ => return 1
