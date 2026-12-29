import AbiLean.SysvCxxTlsReentrant

open AbiLean.SysvCxxTlsReentrant

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      toString (broken p) :: (events p).map toString))
