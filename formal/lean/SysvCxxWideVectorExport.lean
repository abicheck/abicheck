import AbiLean.SysvCxxWideVector

open AbiLean.SysvCxxWideVector

def main : IO Unit :=
  transitions.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      toString (placement p).1 :: toString (placement p).2 ::
      toString (resultPlacement p).1 :: toString (resultPlacement p).2 ::
      toString (pressurePlacement 7 p).1 :: toString (pressurePlacement 7 p).2 ::
      toString (pressurePlacement 8 p).1 :: toString (pressurePlacement 8 p).2 ::
      toString (mixedFits 5 7) :: toString (mixedPlacement 5 p).1 :: toString (mixedPlacement 5 p).2 ::
      toString (mixedFits 6 7) :: toString (mixedPlacement 6 p).1 :: toString (mixedPlacement 6 p).2 ::
      toString (diagnostic p) ::
      (native p).map toString))
