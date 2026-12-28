import AbiLean.SysvCxxVectorPrefix

open AbiLean.SysvCxxVectorPrefix

def main : IO Unit :=
  transitions.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      toString (endpoints p).1.1 :: toString (endpoints p).1.2 ::
      toString (endpoints p).2.1 :: toString (endpoints p).2.2 ::
      toString (prefixChange p) :: toString (tailChanged p) :: toString (transportSlot p) ::
      (native p).map toString))
