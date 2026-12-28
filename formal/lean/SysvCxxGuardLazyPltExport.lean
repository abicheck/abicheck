import AbiLean.SysvCxxGuardLazyPlt

open AbiLean.SysvCxxGuardLazyPlt

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (exportFinding p) ::
      toString (broken p) :: (runtime p).map toString))
