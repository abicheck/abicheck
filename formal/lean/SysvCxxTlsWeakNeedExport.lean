import AbiLean.SysvCxxTlsWeakNeed

open AbiLean.SysvCxxTlsWeakNeed

def main : IO Unit :=
  profiles.forM fun p =>
    IO.println (String.intercalate "," (variantName p.1 :: clientName p ::
      toString (defaultValue p.1) :: toString (broken p) :: (runtime p).map toString))
