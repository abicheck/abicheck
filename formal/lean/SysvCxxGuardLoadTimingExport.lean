import AbiLean.SysvCxxGuardLoadTiming

open AbiLean.SysvCxxGuardLoadTiming

def main : IO Unit :=
  profiles.forM fun p => do
    let some observation := runtimeFromRelocations p
      | throw (IO.userError s!"missing relocation for {caseName p}")
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) :: toString (added p) ::
      toString (broken p) :: observation.map toString))
