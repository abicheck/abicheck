import AbiLean.SysvSignedBitFields

open AbiLean.SysvSignedBitFields

def main (args : List String) : IO UInt32 := do
  match args with
  | [] =>
    widths.forM fun w => (probes w).forM (fun raw => IO.println (csvRow (count w) raw))
    return 0
  | ["basis"] => basis.forM (fun raw => IO.println (csvRow 5 raw)); return 0
  | ["window"] =>
    widths.forM fun w => (probes w).forM fun raw =>
      [false, true].forM fun background => IO.println (windowRow (count w) raw background)
    return 0
  | _ => return 1
