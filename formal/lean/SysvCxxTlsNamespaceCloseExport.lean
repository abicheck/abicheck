import AbiLean.SysvCxxTlsNamespaceClose

open AbiLean.SysvCxxTlsNamespaceClose

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      toString (broken p) :: (runtime p).map toString))
