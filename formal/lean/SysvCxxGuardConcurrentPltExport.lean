import AbiLean.SysvCxxGuardConcurrentPlt

open AbiLean.SysvCxxGuardConcurrentPlt

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (nameFinding p) ::
      toString (broken p) :: (runtime p).map toString))
