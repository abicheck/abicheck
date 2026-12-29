import AbiLean.SysvCxxGuardLoadTiming

open AbiLean.SysvCxxGuardLoadTiming

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) :: toString (added p) ::
      toString (broken p) :: (runtime p).map toString))
