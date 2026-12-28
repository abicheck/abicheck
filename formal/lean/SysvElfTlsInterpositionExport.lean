import AbiLean.SysvElfTlsInterposition

open AbiLean.SysvElfTlsInterposition

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      ((trace schedule p).flatten.map toString)))
