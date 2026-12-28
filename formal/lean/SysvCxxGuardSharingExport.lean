import AbiLean.SysvCxxGuardSharing

open AbiLean.SysvCxxGuardSharing

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (exportedGuardRemoved p) ::
      toString (broken p) :: (runtime p).map toString))
