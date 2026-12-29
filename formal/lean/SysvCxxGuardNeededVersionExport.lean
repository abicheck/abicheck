import AbiLean.SysvCxxGuardNeededVersion

open AbiLean.SysvCxxGuardNeededVersion

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      toString (movedSymbol p) :: toString (removedNode p) :: toString (broken p) ::
      (runtime p).map toString))
