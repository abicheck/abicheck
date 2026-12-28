import AbiLean.SysvOveralignedRecords

open AbiLean.SysvOveralignedRecords

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => fixtures.forM (fun f => IO.println (row f)); return 0
  | ["basis"] => basis.forM (fun f => IO.println (row f)); return 0
  | _ => return 1
