import AbiLean.SysvCxxVttLifetime

open AbiLean.SysvCxxVttLifetime

def main (args : List String) : IO Unit :=
  (if args.contains "--compact" then basis else edits).forM fun e => do
    let (first, last) := named e
    IO.println (String.intercalate "," ([label e.1, label e.2, first.label, last.label] ++
      ([.construction, .completeObject, .destruction].map fun q => toString (phase e.1 q)) ++
      ([.construction, .completeObject, .destruction].map fun q => toString (phase e.2 q))))
