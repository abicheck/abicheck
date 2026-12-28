import AbiLean.SysvCxxGuardThirdScope

open AbiLean.SysvCxxGuardThirdScope

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (addedExports p).1 ::
      toString (addedExports p).2 :: toString (broken p) :: (runtime p).map toString))
