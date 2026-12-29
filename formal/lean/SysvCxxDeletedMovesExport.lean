import AbiLean.SysvCxxDeletedMoves

open AbiLean.SysvCxxDeletedMoves

def main : IO Unit :=
  edits.forM fun e => do
    let probes := [Probe.baseArgument, .baseReturn, .baseDestination, .derivedArgument, .derivedReturn, .derivedDestination]
    let observations := [false, true].flatMap fun clang => probes.map fun q => toString (value clang q e)
    IO.println (String.intercalate "," (caseName e :: caseName (key e) ::
      toString (gccChanged e) :: toString (clangChanged e) :: observations))
