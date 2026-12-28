import AbiLean.SysvCxxGuardMixedScope

open AbiLean.SysvCxxGuardMixedScope

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (bindingFindings p).1 ::
      toString (bindingFindings p).2 :: toString (broken p) :: (runtime p).map toString))
