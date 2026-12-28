import AbiLean.SysvCxxDiamondJoint

open AbiLean.SysvCxxDiamondJoint

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => edits.forM (fun e => IO.println (csvRow e)); return 0
  | ["basis"] => basis.forM (fun e => IO.println (csvRow e)); return 0
  | ["diagnostics"] => diagnosticBasis.forM (fun e => IO.println (csvRow e)); return 0
  | _ => return 1
