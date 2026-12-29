import AbiLean.SysvCxxDiamondRankedJoint

open AbiLean.SysvCxxDiamondRankedJoint

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => edits.forM (fun e => IO.println (csvRow e)); return 0
  | ["basis"] => runtimeBasis.forM (fun e => IO.println (csvRow e)); return 0
  | ["diagnostics"] => exportBasis.forM (fun e => IO.println (csvRow e)); return 0
  | _ => return 1
