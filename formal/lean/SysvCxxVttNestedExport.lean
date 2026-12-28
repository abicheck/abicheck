import AbiLean.SysvCxxVttNested

open AbiLean.SysvCxxVttLifetime
open AbiLean.SysvCxxVttNested (trace)

def main (args : List String) : IO Unit :=
  (if args.contains "--compact" then basis else edits).forM fun e => do
    let (nested, standalone) := named e
    IO.println (String.intercalate "," ([label e.1, label e.2, nested.label, standalone.label] ++
      (trace e.1).map toString ++ (trace e.2).map toString))
