import AbiLean.SysvElfTlsNamespaces

open AbiLean.SysvElfTlsNamespaces

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      toString (broken p) :: (runtimeFromBindings p).map toString))
