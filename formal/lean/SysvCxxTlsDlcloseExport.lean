import AbiLean.SysvCxxTlsDlclose

open AbiLean.SysvCxxTlsDlclose

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: toString (broken p) ::
      (runtime p).map toString))
