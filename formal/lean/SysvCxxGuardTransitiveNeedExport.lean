import AbiLean.SysvCxxGuardTransitiveNeed

open AbiLean.SysvCxxGuardTransitiveNeed

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      p.1.label :: p.2.1.label :: toString (broken p) ::
      ((runtime p) ++ (startup p)).map toString))
