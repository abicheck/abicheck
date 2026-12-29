import AbiLean.SysvCxxVttDispatch

open AbiLean.SysvCxxVttDispatch

def main : IO Unit :=
  edits.forM fun e =>
    IO.println (String.intercalate "," [name e, (kind e).label,
      toString (construction e.1), toString (construction e.2), "30"])
