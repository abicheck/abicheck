import AbiLean.SysvUnnamedBitFields

open AbiLean.SysvUnnamedBitFields

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => widths.forM (fun width => IO.println (csvRow width)); return 0
  | ["basis"] => basis.forM (fun width => IO.println (csvRow width)); return 0
  | _ => return 1
