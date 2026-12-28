import AbiLean.SysvCxxTlsLifecycle

open AbiLean.SysvCxxTlsLifecycle

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: (trace schedule p).map toString))
