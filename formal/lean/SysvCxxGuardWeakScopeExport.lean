import AbiLean.SysvCxxGuardWeakScope

open AbiLean.SysvCxxGuardWeakScope

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (bindingFinding p) ::
      toString (broken p) :: (runtime p).map toString))
