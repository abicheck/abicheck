import AbiLean.SysvUnionBitFields

open AbiLean.SysvUnionBitFields

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => probes.forM (fun alt => IO.println (csvRow alt)); return 0
  | ["basis"] => basis.forM (fun alt => IO.println (csvRow alt)); return 0
  | _ => return 1
