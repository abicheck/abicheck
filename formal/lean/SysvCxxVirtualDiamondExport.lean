import AbiLean.SysvCxxVirtualDiamond

open AbiLean.SysvCxxVirtualDiamond

def main : IO Unit :=
  edits.forM fun e =>
    IO.println (String.intercalate "," ([label e, label (key e), toString (broken e)] ++
      (native false e).map toString ++ (native true e).map toString))
