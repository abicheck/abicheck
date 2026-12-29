import AbiLean.SysvCxxUniqueRetention

open AbiLean.SysvCxxUniqueRetention

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (broken p) ::
      toString (l0 p) :: (runtime p).map toString))
