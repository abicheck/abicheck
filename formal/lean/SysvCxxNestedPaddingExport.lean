import AbiLean.SysvCxxNestedPadding

open AbiLean.SysvCxxNestedPadding

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (breaks p) ::
      (geometryFromPlacement p).map toString))
