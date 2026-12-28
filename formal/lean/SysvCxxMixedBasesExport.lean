import AbiLean.SysvCxxMixedBases

open AbiLean.SysvCxxMixedBases

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (broken p) ::
      ((shape ++ oldOffsets p ++ shape ++ offsets p).map toString)))
