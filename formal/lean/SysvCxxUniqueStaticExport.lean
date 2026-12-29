import AbiLean.SysvCxxUniqueStatic

open AbiLean.SysvCxxUniqueStatic

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (broken p) ::
      toString (l0 p).1 :: toString (l0 p).2 :: (runtime p).map toString))
