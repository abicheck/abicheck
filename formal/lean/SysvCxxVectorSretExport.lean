import AbiLean.SysvCxxVectorSret

open AbiLean.SysvCxxVectorSret

def main : IO Unit :=
  transitions.forM fun p =>
    IO.println (String.intercalate "," (caseName p :: caseName (representative p) ::
      toString (endpoints p).1.1 :: toString (endpoints p).1.2.1 :: toString (endpoints p).1.2.2 ::
      toString (endpoints p).2.1 :: toString (endpoints p).2.2.1 :: toString (endpoints p).2.2.2 ::
      toString (resultChanged p) :: toString (vectorChanged p) :: toString (argumentSlot p) ::
      (native p).map toString))
