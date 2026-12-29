import AbiLean.SysvCxxDiamondFullRuntime

open AbiLean.SysvCxxDiamondFullRuntime

def main (args : List String) : IO UInt32 := do
  match args with
  | [] => layouts.forM (fun v => IO.println (profileRow v)); return 0
  | ["basis"] => runtimeBasis.forM (fun e => IO.println (basisRow e)); return 0
  | _ => return 1
