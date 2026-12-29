import AbiLean.SysvCxxGuardUnversionedNeed

open AbiLean.SysvCxxGuardUnversionedNeed

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      toString (hasVersionDefinitions p) :: toString (hasRequestedNode p) :: toString (broken p) ::
      ((runtime p) ++ (startup p)).map toString))
