import AbiLean.SysvCxxTlsHook

open AbiLean.SysvCxxTlsHook

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," [caseName p, caseName (representative p),
      toString (if linkFailure p then 127 else 0), toString (weakFirst p)])
