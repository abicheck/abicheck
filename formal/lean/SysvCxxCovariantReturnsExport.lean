import AbiLean.SysvCxxCovariantReturns

open AbiLean.SysvCxxCovariantReturns

def main : IO Unit :=
  edits.forM fun e => do
    let probes := [Probe.qualified, .qualifiedThis, .receiverOffset, .returnOffset,
      .baseAddress, .virtualThis, .nullAddress, .nullThis]
    let values := probes.map fun p => toString (value p e)
    IO.println (String.intercalate "," (label e :: label (key e) :: toString (broken e) :: values))
