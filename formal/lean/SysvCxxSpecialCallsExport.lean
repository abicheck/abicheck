import AbiLean.SysvCxxSpecialCalls

open AbiLean.SysvCxxSpecialCalls

def main : IO Unit :=
  edits.forM fun e => do
    let values := [Probe.argument, .returned, .box].map fun q => toString (value q e)
    IO.println (String.intercalate "," (caseName e :: caseName (canonical e) :: toString (broken e) :: values))
